"""Post-traitements en flux : raccord SOLA, limiteur, gain."""

from __future__ import annotations

import numpy as np


class SolaCrossfader:
    """Raccord SOLA (Synchronized Overlap-Add, d'après DDSP-SVC / RVC).

    Chaque bloc produit par le moteur dépasse de ``buffer + search``
    échantillons. On cherche dans ``search`` le décalage qui maximise la
    corrélation normalisée avec la fin du bloc précédent, puis on applique un
    fondu en puissance constante (sin²).
    """

    def __init__(self, buffer_frames: int, search_frames: int):
        self.n = int(buffer_frames)
        self.search = int(search_frames)
        t = np.linspace(0.0, 1.0, self.n, dtype=np.float32)
        self.fade_in = (np.sin(0.5 * np.pi * t) ** 2).astype(np.float32)
        self.fade_out = 1.0 - self.fade_in
        self.buffer = np.zeros(self.n, dtype=np.float32)
        self.last_offset = 0

    def reset(self) -> None:
        self.buffer[:] = 0.0

    def process(self, wav: np.ndarray, block: int) -> np.ndarray:
        wav = np.asarray(wav, dtype=np.float32)
        if len(wav) < block + self.n + self.search:
            wav = np.pad(wav, (0, block + self.n + self.search - len(wav)))
        seg = wav[: self.n + self.search]
        if np.any(self.buffer) and np.any(seg):
            nom = np.correlate(seg, self.buffer, mode="valid")
            energy = np.convolve(seg * seg, np.ones(self.n, dtype=np.float32), mode="valid")
            den = np.sqrt(energy + 1e-8)
            offset = int(np.argmax(nom / den))
        else:
            offset = 0
        self.last_offset = offset
        out = wav[offset:].copy()
        out[: self.n] = out[: self.n] * self.fade_in + self.buffer * self.fade_out
        self.buffer = out[block : block + self.n].copy()
        return out[:block]


class Limiter:
    """Limiteur crête simple à attaque instantanée et relâchement exponentiel.

    Évite toute saturation numérique dans le micro virtuel (WebRTC écrête
    durement au-delà de 0 dBFS).
    """

    def __init__(self, sample_rate: int, ceiling_db: float = -1.0, release_ms: float = 80.0):
        self.ceiling = float(10 ** (ceiling_db / 20))
        self.release = float(np.exp(-1.0 / (sample_rate * release_ms / 1000.0)))
        self.gain = 1.0

    def process(self, x: np.ndarray) -> np.ndarray:
        peak = float(np.max(np.abs(x))) if x.size else 0.0
        target = 1.0 if peak <= self.ceiling else self.ceiling / peak
        if target < self.gain:
            self.gain = target
            return (x * self.gain).astype(np.float32)
        # Relâchement progressif sur le bloc
        n = len(x)
        rel = self.release ** np.arange(1, n + 1, dtype=np.float64)
        g = target - (target - self.gain) * rel
        self.gain = float(g[-1]) if n else self.gain
        y = x * g.astype(np.float32)
        np.clip(y, -self.ceiling, self.ceiling, out=y)
        return y.astype(np.float32)


def apply_gain(x: np.ndarray, gain: float) -> np.ndarray:
    if gain == 1.0:
        return x
    return (x * np.float32(gain)).astype(np.float32)
