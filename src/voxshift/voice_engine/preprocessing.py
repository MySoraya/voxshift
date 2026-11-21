"""Pré-traitements en flux appliqués avant le moteur vocal."""

from __future__ import annotations

import numpy as np
from scipy.signal import butter, lfilter, lfilter_zi


class HighPassFilter:
    """Passe-haut Butterworth d'ordre 2 avec état (supprime ronflements/DC)."""

    def __init__(self, sample_rate: int, cutoff_hz: float = 70.0):
        self.enabled = cutoff_hz > 0
        if self.enabled:
            self.b, self.a = butter(2, cutoff_hz / (sample_rate / 2), btype="highpass")
            self.zi = lfilter_zi(self.b, self.a) * 0.0

    def process(self, x: np.ndarray) -> np.ndarray:
        if not self.enabled:
            return x
        y, self.zi = lfilter(self.b, self.a, x, zi=self.zi)
        return y.astype(np.float32)


class NoiseGate:
    """Porte de bruit douce avec hystérésis et maintien.

    Coupe le souffle entre les phrases (le modèle IA « invente » sinon des
    sons à partir du bruit de fond). Les transitions sont lissées sur 10 ms.
    """

    def __init__(self, sample_rate: int, threshold_db: float = -55.0, hold_ms: float = 150.0, hysteresis_db: float = 4.0):
        self.sr = sample_rate
        self.frame = sample_rate // 100
        self.set_threshold(threshold_db, hysteresis_db)
        self.hold_frames = int(hold_ms / 10)
        self.hold = 0
        self.gain = 0.0
        self.open = False

    def set_threshold(self, threshold_db: float, hysteresis_db: float = 4.0) -> None:
        self.threshold_db = threshold_db
        self.open_thr = 10 ** ((threshold_db + hysteresis_db / 2) / 20)
        self.close_thr = 10 ** ((threshold_db - hysteresis_db / 2) / 20)

    def process(self, x: np.ndarray) -> np.ndarray:
        if self.threshold_db <= -90:
            return x
        out = np.empty_like(x)
        f = self.frame
        for start in range(0, len(x), f):
            seg = x[start : start + f]
            level = float(np.sqrt(np.mean(seg * seg))) if len(seg) else 0.0
            if level >= self.open_thr:
                self.open, self.hold = True, self.hold_frames
            elif level < self.close_thr:
                if self.hold > 0:
                    self.hold -= 1
                else:
                    self.open = False
            target = 1.0 if self.open else 0.0
            ramp = np.linspace(self.gain, target, len(seg), endpoint=True, dtype=np.float32)
            out[start : start + f] = seg * ramp
            self.gain = target
        return out
