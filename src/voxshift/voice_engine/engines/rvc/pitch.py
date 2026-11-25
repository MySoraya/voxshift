"""Extracteurs de fréquence fondamentale (F0) pour RVC.

Tous renvoient une F0 en Hz par trame de 10 ms (saut de 160 échantillons à
16 kHz), longueur ``N // 160 + 1``, 0 pour les trames non voisées.

* ``rmvpe`` — réseau RMVPE (le plus fidèle à l'intonation, recommandé) ;
* ``yin``   — algorithme YIN sans modèle (rapide, moins robuste au bruit).
"""

from __future__ import annotations

import logging
from pathlib import Path

import numpy as np
import torch

from voxshift.voice_engine.dsp_utils import yin_f0
from voxshift.voice_engine.model_loader import safe_torch_load

log = logging.getLogger(__name__)

SR16 = 16000
HOP16 = 160


class PitchExtractor:
    name = "base"

    #: granularité requise sur la longueur d'entrée (RMVPE travaille par 32 trames)
    def extract(self, wav16k: np.ndarray | torch.Tensor) -> np.ndarray:  # pragma: no cover - interface
        raise NotImplementedError

    def preferred_length(self, n: int) -> int:
        return n


class YinPitch(PitchExtractor):
    name = "yin"

    def __init__(self, fmin: float = 50.0, fmax: float = 1100.0):
        self.fmin, self.fmax = fmin, fmax

    def extract(self, wav16k):
        x = wav16k.detach().cpu().numpy() if torch.is_tensor(wav16k) else np.asarray(wav16k)
        return yin_f0(x, SR16, HOP16, frame=1024, fmin=max(60.0, self.fmin), fmax=min(1000.0, self.fmax))


class RMVPEPitch(PitchExtractor):
    """Wrapper d'inférence RMVPE (réseau vendu depuis RVC, MIT)."""

    name = "rmvpe"

    def __init__(self, model_path: Path, sha256: str | None = None, threshold: float = 0.03):
        from .rmvpe_net import E2E, MelSpectrogram

        self.threshold = threshold
        self.mel = MelSpectrogram(False, 128, SR16, 1024, HOP16, None, 30, 8000)
        model = E2E(4, 1, (2, 2))
        state = safe_torch_load(model_path, expected_sha256=sha256)
        model.load_state_dict(state)
        self.model = model.float().eval()
        cents = 20 * np.arange(360) + 1997.3794084376191
        self.cents_mapping = np.pad(cents, (4, 4))

    def preferred_length(self, n: int) -> int:
        # RVC temps réel : multiple de 5120 moins un saut, pour éviter le bourrage interne
        return 5120 * ((n - 1) // 5120 + 1) - HOP16

    @torch.inference_mode()
    def extract(self, wav16k):
        audio = wav16k if torch.is_tensor(wav16k) else torch.from_numpy(np.ascontiguousarray(wav16k, dtype=np.float32))
        audio = audio.float()
        if audio.dim() == 1:
            audio = audio.unsqueeze(0)
        mel = self.mel(audio, center=True)
        n_frames = mel.shape[-1]
        n_pad = 32 * ((n_frames - 1) // 32 + 1) - n_frames
        if n_pad > 0:
            mel = torch.nn.functional.pad(mel, (0, n_pad), mode="constant")
        hidden = self.model(mel)[:, :n_frames]
        salience = hidden.squeeze(0).cpu().numpy()
        return self._decode(salience)

    def _decode(self, salience: np.ndarray) -> np.ndarray:
        center = np.argmax(salience, axis=1)
        sal = np.pad(salience, ((0, 0), (4, 4)))
        center += 4
        idx = center[:, None] + np.arange(-4, 5)[None, :]
        rows = np.arange(sal.shape[0])[:, None]
        todo_sal = sal[rows, idx]
        todo_cents = self.cents_mapping[idx]
        cents = np.sum(todo_sal * todo_cents, 1) / np.maximum(np.sum(todo_sal, 1), 1e-9)
        cents[np.max(sal, axis=1) <= self.threshold] = 0
        f0 = 10 * (2 ** (cents / 1200))
        f0[f0 == 10] = 0
        return f0.astype(np.float32)


def f0_to_coarse(f0: np.ndarray, f0_min: float = 50.0, f0_max: float = 1100.0) -> np.ndarray:
    """Quantification mel 1..255 attendue par l'embedding de hauteur RVC."""
    mel_min = 1127 * np.log(1 + f0_min / 700)
    mel_max = 1127 * np.log(1 + f0_max / 700)
    f0_mel = 1127 * np.log(1 + np.maximum(f0, 0) / 700)
    pos = f0_mel > 0
    f0_mel[pos] = (f0_mel[pos] - mel_min) * 254 / (mel_max - mel_min) + 1
    f0_mel[f0_mel <= 1] = 1
    f0_mel[f0_mel > 255] = 255
    return np.rint(f0_mel).astype(np.int64)
