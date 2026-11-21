"""Fonctions DSP partagées (sans dépendance lourde : numpy + scipy)."""

from __future__ import annotations

import math
from fractions import Fraction

import numpy as np
from scipy.signal import resample_poly

EPS = 1e-10


# --------------------------------------------------------------------- niveaux
def rms(x: np.ndarray) -> float:
    if x.size == 0:
        return 0.0
    return float(np.sqrt(np.mean(np.square(x, dtype=np.float64))))


def to_db(value: float, floor_db: float = -120.0) -> float:
    if value <= 0:
        return floor_db
    return max(floor_db, 20.0 * math.log10(value))


def db_to_gain(db: float) -> float:
    return float(10.0 ** (db / 20.0))


def frame_rms(x: np.ndarray, frame: int, hop: int) -> np.ndarray:
    """RMS par trames centrées (équivalent librosa.feature.rms, center=True, pad constant)."""
    pad = frame // 2
    xp = np.pad(x.astype(np.float32, copy=False), (pad, pad))
    n = 1 + (len(xp) - frame) // hop
    if n <= 0:
        return np.zeros(1, dtype=np.float32)
    idx = np.arange(frame)[None, :] + hop * np.arange(n)[:, None]
    return np.sqrt(np.mean(np.square(xp[idx]), axis=1)).astype(np.float32)


# ---------------------------------------------------------- ré-échantillonnage
def resample(x: np.ndarray, sr_in: int, sr_out: int) -> np.ndarray:
    """Ré-échantillonnage polyphase (longueur de sortie déterministe)."""
    if sr_in == sr_out:
        return x.astype(np.float32, copy=False)
    frac = Fraction(sr_out, sr_in)
    y = resample_poly(x.astype(np.float32, copy=False), frac.numerator, frac.denominator)
    return y.astype(np.float32, copy=False)


# ------------------------------------------------------------ banc de filtres
def _hz_to_mel(f: np.ndarray | float, htk: bool) -> np.ndarray:
    f = np.asanyarray(f, dtype=np.float64)
    if htk:
        return 2595.0 * np.log10(1.0 + f / 700.0)
    # Échelle de Slaney (identique à librosa)
    f_sp = 200.0 / 3
    mels = f / f_sp
    min_log_hz = 1000.0
    min_log_mel = min_log_hz / f_sp
    logstep = np.log(6.4) / 27.0
    return np.where(f >= min_log_hz, min_log_mel + np.log(np.maximum(f, EPS) / min_log_hz) / logstep, mels)


def _mel_to_hz(m: np.ndarray, htk: bool) -> np.ndarray:
    m = np.asanyarray(m, dtype=np.float64)
    if htk:
        return 700.0 * (10.0 ** (m / 2595.0) - 1.0)
    f_sp = 200.0 / 3
    freqs = f_sp * m
    min_log_hz = 1000.0
    min_log_mel = min_log_hz / f_sp
    logstep = np.log(6.4) / 27.0
    return np.where(m >= min_log_mel, min_log_hz * np.exp(logstep * (m - min_log_mel)), freqs)


def mel_filterbank(
    sr: int,
    n_fft: int,
    n_mels: int = 128,
    fmin: float = 0.0,
    fmax: float | None = None,
    htk: bool = False,
    norm: str | None = "slaney",
) -> np.ndarray:
    """Ré-implémentation fidèle de ``librosa.filters.mel`` (normalisation Slaney)."""
    if fmax is None:
        fmax = sr / 2.0
    n_freqs = 1 + n_fft // 2
    fftfreqs = np.fft.rfftfreq(n=n_fft, d=1.0 / sr)
    mel_pts = np.linspace(_hz_to_mel(fmin, htk), _hz_to_mel(fmax, htk), n_mels + 2)
    mel_f = _mel_to_hz(mel_pts, htk)
    fdiff = np.diff(mel_f)
    ramps = np.subtract.outer(mel_f, fftfreqs)
    weights = np.zeros((n_mels, n_freqs), dtype=np.float64)
    for i in range(n_mels):
        lower = -ramps[i] / fdiff[i]
        upper = ramps[i + 2] / fdiff[i + 1]
        weights[i] = np.maximum(0.0, np.minimum(lower, upper))
    if norm == "slaney":
        enorm = 2.0 / (mel_f[2 : n_mels + 2] - mel_f[:n_mels])
        weights *= enorm[:, None]
    return weights.astype(np.float32)


# ------------------------------------------------------------- hauteur (YIN)
def yin_f0(
    x: np.ndarray,
    sr: int,
    hop: int,
    frame: int = 1024,
    fmin: float = 60.0,
    fmax: float = 900.0,
    threshold: float = 0.15,
) -> np.ndarray:
    """Estimation de F0 par YIN (vectorisée, sans modèle).

    Renvoie une valeur par saut ``hop`` (0 = non voisé). Utilisée par le moteur
    DSP, la calibration de la voix et comme repli quand aucun modèle de hauteur
    n'est disponible.
    """
    x = x.astype(np.float32, copy=False)
    tau_min = max(2, int(sr / fmax))
    tau_max = min(frame - 1, int(sr / fmin))
    n_frames = 1 + len(x) // hop
    pad = frame // 2
    xp = np.pad(x, (pad, pad + frame))
    idx = np.arange(frame)[None, :] + hop * np.arange(n_frames)[:, None]
    frames = xp[idx].astype(np.float64)
    w = frame // 2
    # Fonction de différence via FFT : r(τ) = Σ_{j<W} x_j · x_{j+τ}
    # (la corrélation doit porter sur la demi-fenêtre W, pas sur toute la trame)
    fft_n = 1 << int(math.ceil(math.log2(2 * frame)))
    spec_full = np.fft.rfft(frames, fft_n, axis=1)
    spec_head = np.fft.rfft(frames[:, :w], fft_n, axis=1)
    acf = np.fft.irfft(spec_full * np.conj(spec_head), fft_n, axis=1)[:, : tau_max + 1]
    sq = np.cumsum(np.square(frames), axis=1)
    energy0 = sq[:, w - 1]
    # Somme glissante sur [tau, tau+w)
    taus = np.arange(tau_max + 1)
    end = np.minimum(taus + w - 1, frame - 1)
    start = taus - 1
    s_end = sq[:, end]
    s_start = np.where(start >= 0, sq[:, np.maximum(start, 0)], 0.0)
    energy_tau = s_end - s_start
    diff = energy0[:, None] + energy_tau - 2.0 * acf
    diff[:, 0] = 0.0
    # Différence cumulée normalisée
    cum = np.cumsum(diff[:, 1:], axis=1)
    cmnd = np.ones_like(diff)
    cmnd[:, 1:] = diff[:, 1:] * np.arange(1, tau_max + 1)[None, :] / np.maximum(cum, EPS)
    f0 = np.zeros(n_frames, dtype=np.float32)
    seg = cmnd[:, tau_min : tau_max + 1]
    below = seg < threshold
    has = below.any(axis=1)
    first = np.argmax(below, axis=1)
    frame_energy = energy0 / w
    for i in np.nonzero(has & (frame_energy > 1e-6))[0]:
        t = first[i]
        # Descente jusqu'au minimum local
        while t + 1 < seg.shape[1] and seg[i, t + 1] < seg[i, t]:
            t += 1
        tau = t + tau_min
        # Interpolation parabolique
        if 1 <= tau < tau_max:
            a, b, c = cmnd[i, tau - 1], cmnd[i, tau], cmnd[i, tau + 1]
            denom = a - 2 * b + c
            shift = 0.5 * (a - c) / denom if abs(denom) > EPS else 0.0
            tau_f = tau + float(np.clip(shift, -1, 1))
        else:
            tau_f = float(tau)
        f0[i] = sr / tau_f
    return f0


def median_f0(f0: np.ndarray) -> float | None:
    voiced = f0[f0 > 0]
    if voiced.size < 10:
        return None
    return float(np.median(voiced))


def interpolate_unvoiced(f0: np.ndarray) -> np.ndarray:
    """Remplit les trames non voisées par interpolation (comme RVC temps réel)."""
    f0 = f0.astype(np.float32, copy=True)
    uv = f0 <= 0
    if np.any(~uv) and np.any(uv):
        f0[uv] = np.interp(np.nonzero(uv)[0], np.nonzero(~uv)[0], f0[~uv])
    return f0


def semitones_between(f_from: float, f_to: float) -> float:
    return 12.0 * math.log2(f_to / f_from)


class StreamResampler:
    """Ré-échantillonneur en flux à facteur entier (×k ou ÷k), filtre RIF à état.

    Contrairement à un ré-échantillonnage bloc par bloc, l'état du filtre est
    conservé entre les blocs : aucune discontinuité aux frontières.
    Retard : (taps - 1) / 2 échantillons à la fréquence haute (≈ 0,7 ms à 48 kHz).
    """

    def __init__(self, factor: int, direction: str, taps: int = 97):
        from scipy.signal import firwin, lfilter_zi

        if direction not in ("down", "up") or factor < 1:
            raise ValueError("direction 'down' ou 'up', facteur entier ≥ 1")
        self.k = int(factor)
        self.direction = direction
        self.h = firwin(taps, 0.92 / self.k).astype(np.float64)
        self.zi = lfilter_zi(self.h, [1.0]) * 0.0
        self.phase = 0  # décalage de décimation à reporter sur le bloc suivant

    def process(self, x: np.ndarray) -> np.ndarray:
        from scipy.signal import lfilter

        x = np.asarray(x, dtype=np.float64)
        if self.k == 1:
            return x.astype(np.float32)
        if self.direction == "down":
            y, self.zi = lfilter(self.h, [1.0], x, zi=self.zi)
            out = y[self.phase :: self.k]
            self.phase = (self.phase - len(x)) % self.k
            return out.astype(np.float32)
        up = np.zeros(len(x) * self.k)
        up[:: self.k] = x * self.k
        y, self.zi = lfilter(self.h, [1.0], up, zi=self.zi)
        return y.astype(np.float32)

    @property
    def delay_high_rate(self) -> int:
        return (len(self.h) - 1) // 2
