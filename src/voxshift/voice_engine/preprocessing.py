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

    def __init__(
        self, sample_rate: int, threshold_db: float = -55.0, hold_ms: float = 150.0, hysteresis_db: float = 4.0
    ):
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


class SpectralDenoiser:
    """Réduction de bruit en flux (gain de Wiener « decision-directed », Ephraim-Malah).

    * Trames de 20 ms, recouvrement 50 %, fenêtre racine de Hann (reconstruction parfaite).
    * Bruit estimé en continu par suivi des minima de la puissance lissée de chaque bande :
      il s'adapte en quelques secondes (ventilateur, rue, souffle) sans détecteur de voix.
    * Gain plancher (−12 dB à l'intensité par défaut) : évite le « bruit musical » et les
      artefacts métalliques ; la voix n'est jamais coupée, seulement le fond atténué.
    Retard : 20 ms. Coût mesuré : < 1 ms par bloc de 80 ms.
    """

    def __init__(self, sample_rate: int, strength: float = 0.7):
        self.sr = sample_rate
        self.frame = sample_rate // 50  # 20 ms
        self.hop = self.frame // 2
        self.win = np.sqrt(np.hanning(self.frame + 1)[:-1]).astype(np.float64)
        self.set_strength(strength)
        self.reset()

    def set_strength(self, strength: float) -> None:
        self.strength = float(np.clip(strength, 0.0, 1.0))
        self.g_min = 10 ** (-(6 + 14 * self.strength) / 20)  # −6 dB … −20 dB
        self.enabled = self.strength > 0

    BIAS = 2.0  # compensation du biais du minimum (puissance lissée sur ~9 trames)
    WINDOW = 75  # 0,75 s par sous-fenêtre ; le bruit est suivi sur 0,75 à 1,5 s

    def reset(self) -> None:
        nb = self.frame // 2 + 1
        self.fifo_in = np.zeros(self.frame - self.hop)
        self.fifo_out = np.zeros(self.hop)
        self.ola = np.zeros(self.frame)
        self.p_smooth: np.ndarray | None = None
        self.min_cur = np.full(nb, np.inf)
        self.min_prev = np.full(nb, np.inf)
        self.prev_gain = np.ones(nb)
        self.prev_post = np.ones(nb)
        self.frames = 0

    @property
    def latency_frames(self) -> int:
        return self.frame

    def process(self, x: np.ndarray) -> np.ndarray:
        if not self.enabled:
            return x
        self.fifo_in = np.concatenate([self.fifo_in, x.astype(np.float64)])
        outs = []
        while len(self.fifo_in) >= self.frame:
            seg = self.fifo_in[: self.frame]
            self.fifo_in = self.fifo_in[self.hop :]
            outs.append(self._frame(seg))
        if outs:
            self.fifo_out = np.concatenate([self.fifo_out, *outs])
        n = len(x)
        out = self.fifo_out[:n]
        if len(out) < n:
            out = np.pad(out, (0, n - len(out)))
        self.fifo_out = self.fifo_out[n:]
        return out.astype(np.float32)

    def _frame(self, seg: np.ndarray) -> np.ndarray:
        spec = np.fft.rfft(seg * self.win)
        p = spec.real**2 + spec.imag**2
        self.frames += 1
        self.p_smooth = p.copy() if self.p_smooth is None else 0.8 * self.p_smooth + 0.2 * p
        # Statistiques de minima sur deux sous-fenêtres glissantes, biais compensé
        self.min_cur = np.minimum(self.min_cur, self.p_smooth)
        if self.frames % self.WINDOW == 0:
            self.min_prev, self.min_cur = self.min_cur, self.p_smooth.copy()
        self.noise = self.BIAS * np.minimum(self.min_cur, self.min_prev)
        noise = np.maximum(self.noise, 1e-10)
        post = p / noise
        prio = 0.96 * (self.prev_gain**2) * self.prev_post + 0.04 * np.maximum(post - 1.0, 0.0)
        gain = prio / (1.0 + prio)
        gain = np.maximum(gain, self.g_min)
        self.prev_gain, self.prev_post = gain, post
        y = np.fft.irfft(spec * gain, self.frame) * self.win
        self.ola += y
        out = self.ola[: self.hop].copy()
        self.ola = np.concatenate([self.ola[self.hop :], np.zeros(self.hop)])
        return out
