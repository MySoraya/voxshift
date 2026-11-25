"""Moteur DSP (traitement du signal classique — **pas d'IA**).

Vocodeur de phase en flux avec séparation source/filtre par lissage
cepstral :

* la *structure fine* (harmoniques = hauteur) est décalée d'un facteur α ;
* l'*enveloppe spectrale* (formants = timbre) est décalée indépendamment d'un
  facteur β, ce qui évite l'effet « chipmunk » d'un simple changement de
  hauteur ;
* effet robot : phase remise à zéro à chaque trame (hauteur constante).

Sert de repli lorsque RVC ne peut pas tenir le temps réel, et pour les
profils « Robotique ». Sa latence algorithmique est faible (≈ bloc + 43 ms).
"""

from __future__ import annotations

import collections
import math
from typing import Any, ClassVar

import numpy as np

from voxshift.voice_engine.base import StreamSettings, VoiceEngine
from voxshift.voice_engine.dsp_utils import resample, yin_f0

TWO_PI = 2.0 * np.pi


class DSPEngine(VoiceEngine):
    name = "dsp"
    display_name = "DSP (non-IA)"
    is_ai = False

    DEFAULTS: ClassVar[dict[str, Any]] = {
        "pitch_mode": "relative",
        "semitones": 0.0,
        "target_f0_hz": 200.0,
        "formant_shift": 0.0,  # demi-tons
        "robot": False,
        "ring_mod_hz": 0.0,  # modulation en anneau (effet métallique), 0 = désactivé
        "user_f0_hz": None,
        "mix": 1.0,
    }

    def __init__(
        self, settings: StreamSettings, n_fft: int = 2048, hop: int = 256, lifter: int = 40, robot_hop: int = 400
    ):
        super().__init__(settings)
        self.n_fft, self.hop, self.lifter, self.robot_hop = n_fft, hop, lifter, robot_hop
        self.params: dict[str, Any] = dict(self.DEFAULTS)
        self.window = np.hanning(n_fft + 1)[:-1].astype(np.float64)
        # Normalisation de l'addition-recouvrement (fenêtre d'analyse × synthèse)
        self.ola_norm = float(np.sum(self.window**2) / hop)
        self.omega = TWO_PI * np.arange(n_fft // 2 + 1) * hop / n_fft
        self._f0_hist: collections.deque[float] = collections.deque(maxlen=800)
        self.reset()

    def reset(self) -> None:
        self.fifo_in = np.zeros(self.n_fft - self.hop, dtype=np.float64)
        self.fifo_out = np.zeros(2 * self.hop, dtype=np.float64)
        self.ola = np.zeros(self.n_fft, dtype=np.float64)
        self.prev_phase = np.zeros(self.n_fft // 2 + 1)
        self.syn_phase = np.zeros(self.n_fft // 2 + 1)
        self.rs_buf = np.zeros(2, dtype=np.float64)  # flux étiré en attente de ré-échantillonnage
        self.rs_pos = 1.0
        self.ring_phase = 0.0

    def configure(self, params: dict[str, Any]) -> None:
        new = dict(self.params)
        new.update({k: v for k, v in params.items() if k in self.DEFAULTS})
        self.params = new

    @property
    def algorithmic_latency_s(self) -> float:
        return (self.block_frames + self.n_fft) / self.settings.sample_rate

    # ------------------------------------------------------------- hauteur
    def _user_f0(self, p: dict) -> float:
        if p.get("user_f0_hz"):
            return float(p["user_f0_hz"])
        if len(self._f0_hist) >= 40:
            return float(np.median(np.fromiter(self._f0_hist, dtype=np.float32)))
        return 140.0

    def pitch_ratio(self, p: dict | None = None) -> float:
        p = p or self.params
        if p["pitch_mode"] == "target":
            return float(p["target_f0_hz"]) / self._user_f0(p)
        return float(2 ** (float(p["semitones"]) / 12))

    def _track_f0(self, x: np.ndarray) -> None:
        if self.params["pitch_mode"] != "target" or self.params.get("user_f0_hz"):
            return
        x16 = resample(x, self.settings.sample_rate, 16000)
        f0 = yin_f0(x16, 16000, 160, frame=1024)
        self._f0_hist.extend(f0[f0 > 0].tolist())

    # ----------------------------------------------------------- traitement
    def process(self, block: np.ndarray) -> np.ndarray:
        p = self.params
        x = np.asarray(block, dtype=np.float64)
        self._track_f0(x)
        robot = bool(p["robot"])
        alpha = 1.0 if robot else float(np.clip(self.pitch_ratio(p), 0.25, 4.0))
        beta = float(2 ** (float(p["formant_shift"]) / 12))
        self.fifo_in = np.concatenate([self.fifo_in, x])
        outs = []
        hop_a = self.robot_hop if robot else self.hop
        while len(self.fifo_in) >= self.n_fft:
            frame = self.fifo_in[: self.n_fft]
            self.fifo_in = self.fifo_in[hop_a:]
            stretched = self._frame(frame, alpha, beta, robot, hop_a)
            outs.append(self._resample(stretched, alpha))
        if outs:
            self.fifo_out = np.concatenate([self.fifo_out, *outs])
        n = len(x)
        out = self.fifo_out[:n]
        if len(out) < n:
            out = np.pad(out, (0, n - len(out)))
        self.fifo_out = self.fifo_out[n:]
        if p["ring_mod_hz"]:
            t = self.ring_phase + TWO_PI * float(p["ring_mod_hz"]) * np.arange(n) / self.settings.sample_rate
            out = out * (0.6 + 0.4 * np.sin(t))
            self.ring_phase = float((t[-1] + TWO_PI * float(p["ring_mod_hz"]) / self.settings.sample_rate) % TWO_PI)
        mix = float(p["mix"])
        if mix < 1.0:
            out = mix * out
        return out.astype(np.float32)

    def _frame(self, frame: np.ndarray, alpha: float, beta: float, robot: bool, hop: int) -> np.ndarray:
        """Vocodeur de phase : étire la trame d'un facteur α (sortie : hop·α échantillons)."""
        n_fft = self.n_fft
        hop_s = max(1, round(alpha * hop))
        spec = np.fft.rfft(frame * self.window)
        mag = np.abs(spec)
        phase = np.angle(spec)
        k = np.arange(mag.shape[0], dtype=np.float64)
        # Séparation source/filtre par lissage cepstral
        logmag = np.log(mag + 1e-9)
        cep = np.fft.irfft(logmag)
        cep[self.lifter : -self.lifter] = 0.0
        env = np.exp(np.fft.rfft(cep).real)
        fine = mag / np.maximum(env, 1e-9)
        # Après ré-échantillonnage par α, la fréquence g devient α·g : on pré-déforme
        # l'enveloppe pour obtenir au final env(f/β) (formants conservés si β = 1).
        env_new = np.interp(k * alpha / beta, k, env, right=0.0)
        new_mag = fine * env_new
        if robot:
            y_spec = new_mag.astype(np.complex128)  # phase nulle : hauteur constante sr/hop
        else:
            omega = TWO_PI * k * hop / n_fft
            dphi = phase - self.prev_phase - omega
            dphi -= TWO_PI * np.round(dphi / TWO_PI)
            inst = (omega + dphi) / hop  # radians par échantillon
            self.syn_phase = np.mod(self.syn_phase + inst * hop_s, TWO_PI)
            y_spec = new_mag * np.exp(1j * self.syn_phase)
        self.prev_phase = phase
        y = np.fft.irfft(y_spec, n_fft) * self.window / (np.sum(self.window**2) / hop_s)
        self.ola += y
        out = self.ola[:hop_s].copy()
        self.ola = np.concatenate([self.ola[hop_s:], np.zeros(hop_s)])
        return out

    def _resample(self, stretched: np.ndarray, alpha: float) -> np.ndarray:
        """Ré-échantillonnage fractionnaire en flux (interpolation cubique) : lit le flux étiré au pas α."""
        if alpha == 1.0 and self.rs_pos == 1.0 and len(self.rs_buf) == 2:
            buf = np.concatenate([self.rs_buf, stretched])
            self.rs_buf = buf[-2:]
            return buf[1:-1]
        buf = np.concatenate([self.rs_buf, stretched])
        last = len(buf) - 3
        if self.rs_pos > last:
            self.rs_buf = buf
            return np.zeros(0)
        pos = np.arange(self.rs_pos, last, alpha)
        i = np.floor(pos).astype(np.int64)
        t = pos - i
        p0, p1, p2, p3 = buf[i - 1], buf[i], buf[i + 1], buf[i + 2]
        out = p1 + 0.5 * t * (p2 - p0 + t * (2 * p0 - 5 * p1 + 4 * p2 - p3 + t * (3 * (p1 - p2) + p3 - p0)))
        nxt = pos[-1] + alpha
        keep_from = int(np.floor(nxt)) - 1
        self.rs_buf = buf[keep_from:]
        self.rs_pos = nxt - keep_from
        return out


class PassthroughEngine(VoiceEngine):
    """Voix originale (aucune transformation)."""

    name = "passthrough"
    display_name = "Voix originale"
    is_ai = False

    def configure(self, params: dict[str, Any]) -> None:
        pass

    def process(self, block: np.ndarray) -> np.ndarray:
        return np.asarray(block, dtype=np.float32).copy()

    @property
    def algorithmic_latency_s(self) -> float:
        return self.block_frames / self.settings.sample_rate


def semitone_ratio(st: float) -> float:
    return float(math.pow(2.0, st / 12.0))
