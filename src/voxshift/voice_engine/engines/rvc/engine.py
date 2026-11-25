"""Moteur RVC en flux (conversion vocale par IA, réelle).

Algorithme (repris de ``realtime_gui.py``/``rtrvc.py`` du projet RVC, MIT) :

1. une fenêtre glissante conserve ``contexte + fondu + recherche + bloc``
   d'audio à 48 kHz, ré-échantillonnée à 16 kHz ;
2. HuBERT extrait le contenu phonétique de toute la fenêtre (le contexte
   améliore l'articulation) ;
3. la F0 est estimée sur la fin de fenêtre puis décalée (profil) et mise en
   cache ; c'est elle qui porte l'intonation et l'émotion ;
4. le synthétiseur ne génère que la portion utile (``skip_head`` /
   ``return_length``), ce qui divise le coût du décodeur ;
5. l'enveloppe d'intensité d'origine est réappliquée (rythme, accents) puis
   un fondu SOLA raccorde les blocs sans clic.
"""

from __future__ import annotations

import collections
import logging
import math
import threading
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any, ClassVar

import numpy as np
import torch
import torch.nn.functional as F

from voxshift.core.exceptions import EngineUnavailableError, ModelError
from voxshift.voice_engine.base import EngineAvailability, StreamSettings, VoiceEngine
from voxshift.voice_engine.dsp_utils import frame_rms, interpolate_unvoiced, resample
from voxshift.voice_engine.postprocessing import SolaCrossfader

from .pitch import PitchExtractor, RMVPEPitch, YinPitch, f0_to_coarse

log = logging.getLogger(__name__)

SR16 = 16000


# ----------------------------------------------------------- cache de modèles
class _ModelCache:
    """Partage HuBERT / RMVPE / synthétiseurs entre changements de voix."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._items: dict[tuple, Any] = {}

    def get(self, key: tuple, factory):
        with self._lock:
            if key in self._items:
                return self._items[key]
        value = factory()
        with self._lock:
            self._items.setdefault(key, value)
            return self._items[key]

    def clear(self) -> None:
        with self._lock:
            self._items.clear()


MODEL_CACHE = _ModelCache()


@dataclass
class RVCModelPaths:
    synthesizer: Path
    hubert_dir: Path
    rmvpe: Path | None = None
    index: Path | None = None
    synthesizer_sha256: str | None = None
    hubert_sha256: str | None = None
    rmvpe_sha256: str | None = None


@dataclass
class StageTimes:
    hubert: float = 0.0
    f0: float = 0.0
    synth: float = 0.0
    total: float = 0.0


class RVCEngine(VoiceEngine):
    name = "rvc"
    display_name = "RVC v2 (IA)"
    is_ai = True

    DEFAULTS: ClassVar[dict[str, Any]] = {
        "speaker_id": 0,
        "pitch_mode": "relative",  # relative | target
        "semitones": 0.0,
        "target_f0_hz": 200.0,
        "formant_shift": 0.0,  # demi-tons de timbre (taille du conduit vocal)
        "f0_method": "rmvpe",
        "f0_interpolate_unvoiced": True,
        "monotone": False,  # voix « robotique » : hauteur constante
        "index_rate": 0.0,
        "rms_mix_rate": 0.25,  # 0 = suit l'enveloppe d'origine, 1 = enveloppe du modèle
        "silence_threshold_db": -50.0,
        "user_f0_hz": None,  # calibration de la voix de l'utilisateur
        "noise_scale": 0.66666,
    }

    def __init__(self, settings: StreamSettings, paths: RVCModelPaths, torch_threads: int = 0):
        super().__init__(settings)
        if settings.sample_rate % 100:
            raise ValueError("La fréquence du flux doit être un multiple de 100 Hz")
        self.paths = paths
        self.params: dict[str, Any] = dict(self.DEFAULTS)
        if torch_threads > 0:
            torch.set_num_threads(torch_threads)
        self.hubert = None
        self.synth = None
        self.pitch: PitchExtractor | None = None
        self.index = None
        self.big_npy = None
        self.times = StageTimes()
        self._user_f0_hist: collections.deque[float] = collections.deque(maxlen=1500)
        self._load_models()
        self._init_buffers()

    # ---------------------------------------------------------- disponibilité
    @classmethod
    def availability(cls) -> EngineAvailability:
        missing = []
        try:
            import torch  # noqa: F401
        except Exception:
            missing.append("torch")
        if missing:
            return EngineAvailability.unavailable("PyTorch n'est pas installé.", missing)
        return EngineAvailability.ok()

    # -------------------------------------------------------------- chargement
    def _load_models(self) -> None:
        from .hubert import HubertContentEncoder
        from .synthesizer import load_synthesizer

        p = self.paths
        if not Path(p.synthesizer).is_file():
            raise EngineUnavailableError(
                f"Modèle de voix absent : {p.synthesizer}", hint="Téléchargez les modèles depuis l'écran Diagnostic."
            )
        if not (Path(p.hubert_dir) / "pytorch_model.bin").is_file():
            raise EngineUnavailableError(
                "Modèle HuBERT absent.", hint="Téléchargez les modèles depuis l'écran Diagnostic."
            )
        self.hubert = MODEL_CACHE.get(
            ("hubert", str(p.hubert_dir)), lambda: HubertContentEncoder.from_dir(p.hubert_dir, p.hubert_sha256)
        )
        self.synth = MODEL_CACHE.get(
            ("synth", str(p.synthesizer)), lambda: load_synthesizer(p.synthesizer, p.synthesizer_sha256)
        )
        if not self.synth.if_f0:
            raise ModelError("Seuls les modèles RVC avec hauteur (f0) sont pris en charge en temps réel.")
        self._set_pitch_method(self.params["f0_method"])
        if p.index and Path(p.index).is_file():
            self._load_index(Path(p.index))

    def _set_pitch_method(self, method: str) -> None:
        if method == "rmvpe" and self.paths.rmvpe and Path(self.paths.rmvpe).is_file():
            rp = self.paths
            self.pitch = MODEL_CACHE.get(("rmvpe", str(rp.rmvpe)), lambda: RMVPEPitch(rp.rmvpe, rp.rmvpe_sha256))
        else:
            if method == "rmvpe":
                log.warning("RMVPE indisponible : repli sur YIN (intonation moins robuste)")
            self.pitch = YinPitch()

    def _load_index(self, path: Path) -> None:
        try:
            import faiss  # type: ignore
        except Exception:
            log.warning("faiss-cpu non installé : l'index de recherche %s est ignoré", path.name)
            return
        self.index = faiss.read_index(str(path))
        self.big_npy = self.index.reconstruct_n(0, self.index.ntotal)
        log.info("Index de recherche chargé (%d vecteurs)", self.index.ntotal)

    # ---------------------------------------------------------------- tampons
    def _init_buffers(self) -> None:
        s = self.settings
        zc = s.zc
        self.zc = zc
        self.block = s.block_frames
        self.crossfade = s.crossfade_frames
        self.sola_buffer = min(self.crossfade, 4 * zc)
        self.sola_search = zc
        self.extra = s.extra_frames
        total = self.extra + self.crossfade + self.sola_search + self.block
        self.input_wav = np.zeros(total, dtype=np.float32)
        self.input_wav_res = np.zeros(160 * total // zc, dtype=np.float32)
        self.block_16k = 160 * self.block // zc
        self.skip_head = self.extra // zc
        self.return_length = (self.block + self.sola_buffer + self.sola_search) // zc
        self.cache_pitch = np.zeros(1024, dtype=np.int64)
        self.cache_pitchf = np.zeros(1024, dtype=np.float32)
        self.sola = SolaCrossfader(self.sola_buffer, self.sola_search)
        self._gate_tail = np.zeros(3 * zc, dtype=np.float32)
        self._silent_run = 0

    def reset(self) -> None:
        self._init_buffers()

    @property
    def algorithmic_latency_s(self) -> float:
        return (self.block + self.crossfade + self.sola_search) / self.settings.sample_rate

    # -------------------------------------------------------------- paramètres
    def configure(self, params: dict[str, Any]) -> None:
        new = dict(self.params)
        new.update({k: v for k, v in params.items() if k in self.DEFAULTS})
        if new["f0_method"] != self.params.get("f0_method") or self.pitch is None:
            self._set_pitch_method(new["f0_method"])
        new["speaker_id"] = int(max(0, min(int(new["speaker_id"]), self.synth.n_speakers - 1)))
        self.params = new  # affectation atomique : lue au début de chaque bloc

    def describe(self) -> dict[str, Any]:
        d = super().describe()
        d.update(
            model=Path(self.paths.synthesizer).name,
            model_sr=self.synth.tgt_sr,
            version=self.synth.version,
            speakers=self.synth.n_speakers,
            f0_method=self.pitch.name if self.pitch else None,
            index=bool(self.index is not None),
        )
        return d

    # ---------------------------------------------------------------- hauteur
    def _estimated_user_f0(self, p: dict) -> float:
        if p.get("user_f0_hz"):
            return float(p["user_f0_hz"])
        if len(self._user_f0_hist) >= 50:
            return float(np.median(np.fromiter(self._user_f0_hist, dtype=np.float32)))
        return 140.0

    def current_shift_semitones(self, p: dict | None = None) -> float:
        p = p or self.params
        if p["pitch_mode"] == "target":
            return 12.0 * math.log2(float(p["target_f0_hz"]) / self._estimated_user_f0(p))
        return float(p["semitones"])

    def _compute_f0(self, p: dict) -> tuple[np.ndarray, np.ndarray]:
        n = self.block_16k + 800
        n = self.pitch.preferred_length(n)
        n = min(n, len(self.input_wav_res))
        f0 = self.pitch.extract(self.input_wav_res[-n:])
        voiced = f0[f0 > 0]
        if voiced.size:
            self._user_f0_hist.extend(voiced[-self.block_16k // 160 :].tolist())
        if p["f0_interpolate_unvoiced"]:
            f0 = interpolate_unvoiced(f0)
        shift = self.current_shift_semitones(p) - float(p["formant_shift"])
        if p["monotone"]:
            target = float(p["target_f0_hz"]) * 2 ** (-float(p["formant_shift"]) / 12)
            f0 = np.where(f0 > 0, target, 0.0).astype(np.float32)
        else:
            f0 = f0 * (2 ** (shift / 12))
        return f0_to_coarse(f0), f0.astype(np.float32)

    # ------------------------------------------------------------- traitement
    def _gate(self, x: np.ndarray, threshold_db: float) -> np.ndarray:
        if threshold_db <= -90:
            return x
        zc = self.zc
        buf = np.concatenate([self._gate_tail, x])
        self._gate_tail = buf[-3 * zc :].copy()
        n = len(x) // zc
        out = x.copy()
        thr = 10 ** (threshold_db / 20)
        for i in range(n):
            win = buf[i * zc : i * zc + 4 * zc]
            if np.sqrt(np.mean(win * win)) < thr:
                out[i * zc : (i + 1) * zc] = 0.0
        return out

    def process(self, block: np.ndarray) -> np.ndarray:
        t0 = time.perf_counter()
        p = self.params
        b, zc = self.block, self.zc
        x = self._gate(np.asarray(block, dtype=np.float32), float(p["silence_threshold_db"]))

        self.input_wav[:-b] = self.input_wav[b:]
        self.input_wav[-b:] = x
        self.input_wav_res[: -self.block_16k] = self.input_wav_res[self.block_16k :]
        res = resample(self.input_wav[-b - 2 * zc :], self.settings.sample_rate, SR16)
        self.input_wav_res[-self.block_16k - 160 :] = res[160 : 160 + self.block_16k + 160]

        # Économie CPU : si tout le segment utile est silencieux, on ne lance pas l'IA.
        tail = self.input_wav[-(b + self.crossfade + self.sola_search) :]
        if not np.any(tail):
            self._silent_run += 1
            out = self.sola.process(np.zeros(b + self.sola_buffer + self.sola_search, dtype=np.float32), b)
            self.times = StageTimes(total=time.perf_counter() - t0)
            return out
        self._silent_run = 0

        infer = self._infer(p)
        infer = resample(infer, self.synth.tgt_sr, self.settings.sample_rate)
        need = self.return_length * zc
        if len(infer) < need:
            infer = np.pad(infer, (0, need - len(infer)))
        infer = infer[:need]

        rate = float(p["rms_mix_rate"])
        if rate < 1.0:
            ref = self.input_wav[self.extra : self.extra + need]
            infer = _rms_mix(ref, infer, zc, rate)

        out = self.sola.process(infer, b)
        self.times.total = time.perf_counter() - t0
        return out

    @torch.inference_mode()
    def _infer(self, p: dict) -> np.ndarray:
        t0 = time.perf_counter()
        wav = torch.from_numpy(self.input_wav_res).unsqueeze(0)
        feats = self.hubert.extract(wav, self.synth.version)
        feats = torch.cat((feats, feats[:, -1:, :]), 1)
        t1 = time.perf_counter()

        if self.index is not None and float(p["index_rate"]) > 0:
            feats = self._apply_index(feats, float(p["index_rate"]))

        p_len = self.input_wav_res.shape[0] // 160
        factor = 2 ** (float(p["formant_shift"]) / 12)
        return_length2 = int(np.ceil(self.return_length * factor))

        pitch, pitchf = self._compute_f0(p)
        shift = self.block_16k // 160
        self.cache_pitch[:-shift] = self.cache_pitch[shift:]
        self.cache_pitchf[:-shift] = self.cache_pitchf[shift:]
        self.cache_pitch[4 - pitch.shape[0] :] = pitch[3:-1]
        self.cache_pitchf[4 - pitch.shape[0] :] = pitchf[3:-1]
        cache_pitch = torch.from_numpy(self.cache_pitch[-p_len:].copy()).unsqueeze(0)
        cache_pitchf = torch.from_numpy(self.cache_pitchf[-p_len:] * (return_length2 / self.return_length)).unsqueeze(0)
        t2 = time.perf_counter()

        feats = F.interpolate(feats.permute(0, 2, 1), scale_factor=2).permute(0, 2, 1)[:, :p_len, :]
        sid = torch.LongTensor([int(p["speaker_id"])])
        net = self.synth.net_g
        audio = net.infer(
            feats,
            torch.LongTensor([p_len]),
            cache_pitch,
            cache_pitchf,
            sid,
            self.skip_head,
            self.return_length,
            return_length2,
        )[0]
        audio = audio.squeeze().float().numpy()
        upp = self.synth.tgt_sr // 100
        upp_res = int(np.floor(factor * self.synth.tgt_sr // 100))
        if upp_res != upp:
            audio = resample(audio[: self.return_length * upp_res], upp_res * 100, upp * 100)
        t3 = time.perf_counter()
        self.times = StageTimes(hubert=t1 - t0, f0=t2 - t1, synth=t3 - t2)
        return audio

    def _apply_index(self, feats: torch.Tensor, rate: float) -> torch.Tensor:
        start = self.skip_head // 2
        npy = feats[0][start:].cpu().numpy().astype("float32")
        score, ix = self.index.search(npy, k=8)
        if not (ix >= 0).all():
            return feats
        weight = np.square(1 / np.maximum(score, 1e-9))
        weight /= weight.sum(axis=1, keepdims=True)
        npy = np.sum(self.big_npy[ix] * np.expand_dims(weight, axis=2), axis=1)
        feats = feats.clone()
        feats[0][start:] = torch.from_numpy(npy).float() * rate + (1 - rate) * feats[0][start:]
        return feats

    def close(self) -> None:
        self.synth = None
        self.hubert = None


def _rms_mix(ref: np.ndarray, out: np.ndarray, zc: int, rate: float) -> np.ndarray:
    """Réapplique l'enveloppe d'intensité de l'entrée (rms_mix_rate de RVC)."""
    n = len(out)
    r1 = frame_rms(ref[:n], 4 * zc, zc)
    r2 = frame_rms(out, 4 * zc, zc)
    xs = np.linspace(0, 1, n + 1)[:-1]
    r1i = np.interp(xs, np.linspace(0, 1, len(r1)), r1)
    r2i = np.maximum(np.interp(xs, np.linspace(0, 1, len(r2)), r2), 1e-3)
    return (out * np.power(r1i / r2i, 1.0 - rate)).astype(np.float32)
