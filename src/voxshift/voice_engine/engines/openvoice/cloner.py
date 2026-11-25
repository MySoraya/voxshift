"""Clonage de timbre sans entraînement (OpenVoice V2, MyShell, MIT) — conversion de fichiers.

* :meth:`VoiceCloner.embedding` calcule l'empreinte vocale (vecteur de 256
  nombres) d'un extrait de référence (20-60 s recommandées). Seule cette
  empreinte est conservée ; l'enregistrement de référence n'est jamais stocké.
* :meth:`VoiceCloner.convert` transforme un enregistrement : le contenu, le
  rythme et l'intonation viennent de l'enregistrement, le timbre de l'empreinte.

Mesuré sur Ryzen 5 7520U : ≈ 0,7 s de calcul par seconde d'audio. C'est trop
lent pour un appel en direct sur cette machine (voir docs), mais adapté aux
fichiers et messages vocaux.
"""

from __future__ import annotations

import json
import logging
import threading
from collections.abc import Callable
from pathlib import Path

import numpy as np
import torch

from voxshift.core.exceptions import EngineUnavailableError, ModelError
from voxshift.voice_engine.dsp_utils import resample
from voxshift.voice_engine.model_loader import safe_torch_load

from .spectrogram import spectrogram

log = logging.getLogger(__name__)

MIN_REFERENCE_S = 5.0
SEGMENT_S = 15.0
OVERLAP_S = 0.5

_cache: dict[str, VoiceCloner] = {}
_cache_lock = threading.Lock()


class VoiceCloner:
    def __init__(self, model_dir: Path, sha256: str | None = None):
        from .models import SynthesizerTrn

        model_dir = Path(model_dir)
        if not (model_dir / "checkpoint.pth").is_file():
            raise EngineUnavailableError(
                "Modèle OpenVoice V2 absent.", hint="voxshift-cli models download openvoice-v2"
            )
        cfg = json.loads((model_dir / "config.json").read_text(encoding="utf-8"))
        d = cfg["data"]
        self.sr = int(d["sampling_rate"])
        self.n_fft, self.hop, self.win = int(d["filter_length"]), int(d["hop_length"]), int(d["win_length"])
        net = SynthesizerTrn(0, self.n_fft // 2 + 1, n_speakers=0, **cfg["model"])
        missing, _ = net.load_state_dict(safe_torch_load(model_dir / "checkpoint.pth", sha256)["model"], strict=False)
        if missing:
            raise ModelError(f"Poids OpenVoice incompatibles : {missing[:5]}")
        self.net = net.eval()

    @classmethod
    def shared(cls, model_dir: Path, sha256: str | None = None) -> VoiceCloner:
        key = str(Path(model_dir).resolve())
        with _cache_lock:
            if key not in _cache:
                _cache[key] = cls(model_dir, sha256)
            return _cache[key]

    def _spec(self, x: np.ndarray) -> torch.Tensor:
        return spectrogram(
            torch.from_numpy(np.ascontiguousarray(x, dtype=np.float32))[None], self.n_fft, self.hop, self.win
        )

    @torch.inference_mode()
    def embedding(self, audio: np.ndarray, sample_rate: int) -> torch.Tensor:
        """Empreinte vocale (1, 256, 1) d'un extrait de référence."""
        x = resample(np.asarray(audio, dtype=np.float32), sample_rate, self.sr)
        voiced = _trim_silence(x, self.sr)
        if len(voiced) / self.sr < MIN_REFERENCE_S:
            raise ModelError(
                f"Extrait de référence trop court ({len(voiced) / self.sr:.0f} s de parole utile).",
                hint=f"Enregistrez au moins {MIN_REFERENCE_S:.0f} s de parole (idéalement 30 s), sans musique ni bruit.",
            )
        peak = float(np.max(np.abs(voiced))) or 1.0
        return self.net.ref_enc(self._spec(voiced / peak * 0.9).transpose(1, 2)).unsqueeze(-1).float()

    @torch.inference_mode()
    def convert(
        self,
        audio: np.ndarray,
        sample_rate: int,
        target_se: torch.Tensor,
        tau: float = 0.3,
        source_se: torch.Tensor | None = None,
        progress: Callable[[float], None] | None = None,
    ) -> np.ndarray:
        """Convertit ``audio`` vers le timbre ``target_se`` ; renvoie un signal à ``sample_rate``."""
        x = resample(np.asarray(audio, dtype=np.float32), sample_rate, self.sr)
        if len(x) < self.n_fft:
            raise ModelError("Enregistrement trop court pour être converti.")
        if source_se is None:
            try:
                source_se = self.embedding(x, self.sr)
            except ModelError:
                source_se = self.net.ref_enc(self._spec(x).transpose(1, 2)).unsqueeze(-1)
        seg, ov = int(SEGMENT_S * self.sr), int(OVERLAP_S * self.sr)
        out = np.zeros(len(x), dtype=np.float32)
        weight = np.zeros(len(x), dtype=np.float32)
        starts = list(range(0, max(1, len(x) - ov), seg - ov))
        for i, s in enumerate(starts):
            chunk = x[s : s + seg]
            sp = self._spec(chunk)
            y = self.net.voice_conversion(sp, torch.LongTensor([sp.shape[-1]]), source_se, target_se, tau=tau)[0][
                0, 0
            ].numpy()
            y = y[: len(chunk)]
            w = np.ones(len(y), dtype=np.float32)
            if s > 0:
                w[:ov] = np.linspace(0, 1, ov, dtype=np.float32)[: len(y)]
            if s + seg < len(x):
                w[-ov:] = np.minimum(w[-ov:], np.linspace(1, 0, ov, dtype=np.float32))
            out[s : s + len(y)] += y * w
            weight[s : s + len(y)] += w
            if progress:
                progress((i + 1) / len(starts))
        out /= np.maximum(weight, 1e-3)
        # Niveau : même intensité moyenne que l'original
        rin, rout = float(np.sqrt(np.mean(x**2))), float(np.sqrt(np.mean(out**2)))
        if rout > 1e-5:
            out *= min(4.0, rin / rout)
        peak = float(np.max(np.abs(out))) if out.size else 0.0
        if peak > 0.98:
            out *= 0.98 / peak
        return resample(out, self.sr, sample_rate)

    @staticmethod
    def similarity(a: torch.Tensor, b: torch.Tensor) -> float:
        return float(torch.nn.functional.cosine_similarity(a.flatten(), b.flatten(), dim=0))


def _trim_silence(x: np.ndarray, sr: int, frame_ms: int = 30, rel_db: float = -35.0) -> np.ndarray:
    """Retire les silences (garde les trames à moins de 35 dB sous la plus forte)."""
    n = int(sr * frame_ms / 1000)
    k = len(x) // n
    if k == 0:
        return x
    frames = x[: k * n].reshape(k, n)
    e = 10 * np.log10(np.mean(frames**2, axis=1) + 1e-12)
    keep = e > (e.max() + rel_db)
    return frames[keep].reshape(-1) if keep.any() else x
