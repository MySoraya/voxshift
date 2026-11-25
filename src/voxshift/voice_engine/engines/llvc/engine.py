"""Moteur LLVC en flux : conversion vocale IA conçue pour le temps réel sur CPU.

LLVC (Sadov et al., 2023, « Low-latency Real-time Voice Conversion on CPU »)
convertit n'importe quelle voix vers **une** voix cible (modèle publié :
locutrice LibriSpeech 8312, CC BY 4.0). Il traite des tranches de 13 ms à
16 kHz avec des tampons de contexte causaux : pas d'attente de fin de phrase.

Le flux 48 kHz du pipeline est ré-échantillonné en flux (filtres à état)
vers 16 kHz puis remonté à 48 kHz.
"""

from __future__ import annotations

import json
import logging
import time
from pathlib import Path
from typing import Any, ClassVar

import numpy as np
import torch

from voxshift.core.exceptions import EngineUnavailableError, ModelError
from voxshift.voice_engine.base import EngineAvailability, StreamSettings, VoiceEngine
from voxshift.voice_engine.dsp_utils import StreamResampler
from voxshift.voice_engine.model_loader import safe_torch_load

log = logging.getLogger(__name__)

CONFIG_PATH = Path(__file__).with_name("config.json")


def load_llvc(checkpoint: Path, sha256: str | None = None):
    from .model import Net

    cfg = json.loads(CONFIG_PATH.read_text(encoding="utf-8"))
    net = Net(**cfg["model_params"])
    ckpt = safe_torch_load(checkpoint, expected_sha256=sha256)
    state = ckpt["model"] if isinstance(ckpt, dict) and "model" in ckpt else ckpt
    missing, _unexpected = net.load_state_dict(state, strict=False)
    missing = [k for k in missing if not k.endswith("pos_enc.pe")]
    if missing:
        raise ModelError(f"Poids LLVC incompatibles : {missing[:5]}")
    return net.eval(), int(cfg["sr"])


class LLVCEngine(VoiceEngine):
    name = "llvc"
    display_name = "LLVC (IA temps réel)"
    is_ai = True
    DEFAULTS: ClassVar[dict[str, Any]] = {"chunk_factor": 3, "gain_db": 0.0, "loudness_match": 0.8}

    def __init__(self, settings: StreamSettings, checkpoint: Path, sha256: str | None = None, torch_threads: int = 0):
        super().__init__(settings)
        if settings.sample_rate % 16000:
            raise ValueError("LLVC : fréquence du flux multiple de 16 kHz requise")
        if not Path(checkpoint).is_file():
            raise EngineUnavailableError(
                "Modèle LLVC absent.",
                hint="Téléchargez les modèles (écran Diagnostic ou voxshift-cli models download llvc).",
            )
        if torch_threads > 0:
            torch.set_num_threads(torch_threads)
        self.net, self.model_sr = load_llvc(Path(checkpoint), sha256)
        self.ratio = settings.sample_rate // self.model_sr
        self.L = self.net.L
        self.params: dict[str, Any] = dict(self.DEFAULTS)
        self.last_chunk_ms = 0.0
        self.reset()

    @classmethod
    def availability(cls) -> EngineAvailability:
        return EngineAvailability.ok()

    def configure(self, params: dict[str, Any]) -> None:
        new = dict(self.params)
        new.update({k: v for k, v in params.items() if k in self.DEFAULTS})
        changed = new["chunk_factor"] != self.params.get("chunk_factor")
        self.params = new
        if changed:
            self.reset()

    @property
    def chunk_len(self) -> int:
        return self.net.dec_chunk_size * self.L * int(self.params["chunk_factor"])

    def reset(self) -> None:
        self.down = StreamResampler(self.ratio, "down")
        self.up = StreamResampler(self.ratio, "up")
        with torch.inference_mode():
            self.enc_buf, self.dec_buf, self.out_buf = self.net.init_buffers(1, torch.device("cpu"))
            self.conv_ctx = (
                self.net.convnet_pre.init_ctx_buf(1, torch.device("cpu")) if hasattr(self.net, "convnet_pre") else None
            )
        self.front = np.zeros(2 * self.L, dtype=np.float32)
        self.fifo_in = np.zeros(0, dtype=np.float32)
        # Pré-remplissage : couvre l'écart entre taille de bloc et taille de tranche
        self.fifo_out = np.zeros(self.chunk_len, dtype=np.float32)
        self._agc = 2.0

    @property
    def algorithmic_latency_s(self) -> float:
        # bloc + tranche (pré-remplissage) + anticipation 2L + filtres de ré-échantillonnage
        extra16 = self.chunk_len + 2 * self.L
        rs = 2 * self.down.delay_high_rate / self.settings.sample_rate
        return self.block_frames / self.settings.sample_rate + extra16 / self.model_sr + rs

    @torch.inference_mode()
    def process(self, block: np.ndarray) -> np.ndarray:
        x16 = self.down.process(block)
        self.fifo_in = np.concatenate([self.fifo_in, x16])
        C = self.chunk_len
        outs = []
        t0 = time.perf_counter()
        while len(self.fifo_in) >= C:
            cur = self.fifo_in[:C]
            self.fifo_in = self.fifo_in[C:]
            chunk = torch.from_numpy(np.concatenate([self.front, cur]))[None, None]
            self.front = cur[-2 * self.L :].copy()
            y, self.enc_buf, self.dec_buf, self.out_buf, self.conv_ctx = self.net(
                chunk, self.enc_buf, self.dec_buf, self.out_buf, self.conv_ctx, pad=(not self.net.lookahead)
            )
            outs.append(y.squeeze().numpy().astype(np.float32))
        if outs:
            self.last_chunk_ms = (time.perf_counter() - t0) * 1000 / len(outs)
            self.fifo_out = np.concatenate([self.fifo_out, *outs])
        need = len(block) // self.ratio
        out16 = self.fifo_out[:need]
        if len(out16) < need:
            out16 = np.pad(out16, (0, need - len(out16)))
        self.fifo_out = self.fifo_out[need:]
        y48 = self.up.process(out16)
        # Suivi d'intensité : rapproche lentement le niveau de sortie de celui de l'entrée
        # (LLVC produit une sortie ~7 dB plus faible) sans écraser la dynamique de la phrase.
        lm = float(self.params["loudness_match"])
        if lm > 0:
            rin = float(np.sqrt(np.mean(block * block)))
            rout = float(np.sqrt(np.mean(y48 * y48)))
            if rin > 1e-3 and rout > 1e-4:
                target = float(np.clip((rin / rout) ** lm, 0.5, 6.0))
                self._agc = 0.8 * self._agc + 0.2 * target
            y48 = y48 * self._agc
        if self.params["gain_db"]:
            y48 = y48 * float(10 ** (self.params["gain_db"] / 20))
        return y48.astype(np.float32)

    def describe(self) -> dict[str, Any]:
        d = super().describe()
        d.update(
            model_sr=self.model_sr, chunk_ms=1000 * self.chunk_len / self.model_sr, target="LibriSpeech 8312 (féminin)"
        )
        return d
