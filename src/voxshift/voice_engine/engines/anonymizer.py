"""Anonymisation vocale : masquer l'identité d'un locuteur tout en gardant ses paroles.

Deux méthodes, toutes deux avec des paramètres **tirés au hasard à chaque session** (jamais
enregistrés) : deux sessions de la même personne ne sonnent pas pareil, et l'opération ne peut
pas être annulée par quelqu'un qui ignore ces paramètres.

* ``ia``     — conversion LLVC (tous les locuteurs deviennent une même voix cible) puis léger décalage
  aléatoire de hauteur et de timbre. Masquage le plus fort.
* ``mcadams`` — méthode de référence du VoicePrivacy Challenge (Patino et al., 2021) : déformation des
  pôles du filtre LPC par un coefficient de McAdams aléatoire, puis décalage aléatoire de hauteur.
  Très léger, sans IA.
"""

from __future__ import annotations

import os
from typing import Any, ClassVar

import numpy as np
from scipy.signal import lfilter

from voxshift.voice_engine.base import StreamSettings, VoiceEngine
from voxshift.voice_engine.dsp_utils import StreamResampler
from voxshift.voice_engine.engines.dsp import DSPEngine


class McAdamsEngine(VoiceEngine):
    """Anonymisation par coefficient de McAdams (16 kHz, trames de 20 ms, recouvrement 50 %)."""

    name = "mcadams"
    display_name = "Anonymisation McAdams (non-IA)"
    is_ai = False
    LPC_ORDER = 20
    DEFAULTS: ClassVar[dict[str, Any]] = {"alpha": 0.8}

    def __init__(self, settings: StreamSettings):
        super().__init__(settings)
        self.params = dict(self.DEFAULTS)
        self.ratio = settings.sample_rate // 16000
        self.frame, self.hop = 320, 160
        self.win = np.hanning(self.frame + 1)[:-1]
        self.reset()

    def configure(self, params: dict[str, Any]) -> None:
        self.params.update({k: v for k, v in params.items() if k in self.DEFAULTS})

    def reset(self) -> None:
        self.down = StreamResampler(self.ratio, "down")
        self.up = StreamResampler(self.ratio, "up")
        self.fifo_in = np.zeros(self.frame - self.hop)
        self.fifo_out = np.zeros(self.hop)
        self.ola = np.zeros(self.frame)

    @property
    def algorithmic_latency_s(self) -> float:
        return self.block_frames / self.settings.sample_rate + self.frame / 16000

    @staticmethod
    def _lpc(x: np.ndarray, order: int) -> np.ndarray:
        r = np.correlate(x, x, "full")[len(x) - 1 : len(x) + order]
        if r[0] <= 1e-10:
            return np.r_[1.0, np.zeros(order)]
        a = np.zeros(order + 1)
        a[0], err = 1.0, r[0]
        for i in range(1, order + 1):  # Levinson-Durbin
            k = -(r[i] + np.dot(a[1:i], r[i - 1 : 0 : -1])) / err
            a[1 : i + 1] = a[1 : i + 1] + k * np.r_[a[i - 1 : 0 : -1], 1.0]
            err *= 1.0 - k * k
            if err <= 1e-12:
                break
        return a

    def _frame(self, seg: np.ndarray) -> np.ndarray:
        x = seg * self.win
        a = self._lpc(x, self.LPC_ORDER)
        residual = lfilter(a, [1.0], x)
        poles = np.roots(a)
        # Seuls les pôles complexes (formants) sont déplacés : angle φ → φ^α, module conservé.
        cplx = np.abs(poles.imag) > 1e-8
        ang = np.angle(poles[cplx])
        new_ang = np.sign(ang) * np.abs(ang) ** float(self.params["alpha"])
        poles[cplx] = np.abs(poles[cplx]) * np.exp(1j * new_ang)
        a_new = np.real(np.poly(poles))
        y = lfilter([1.0], a_new, residual) * self.win
        if not np.all(np.isfinite(y)):
            y = x * self.win
        self.ola += y
        out = self.ola[: self.hop].copy()
        self.ola = np.r_[self.ola[self.hop :], np.zeros(self.hop)]
        return out

    def process(self, block: np.ndarray) -> np.ndarray:
        self.fifo_in = np.r_[self.fifo_in, self.down.process(block)]
        outs = []
        while len(self.fifo_in) >= self.frame:
            outs.append(self._frame(self.fifo_in[: self.frame]))
            self.fifo_in = self.fifo_in[self.hop :]
        if outs:
            self.fifo_out = np.concatenate([self.fifo_out, *outs])
        need = len(block) // self.ratio
        out = self.fifo_out[:need]
        out = np.pad(out, (0, need - len(out))) if len(out) < need else out
        self.fifo_out = self.fifo_out[need:]
        return self.up.process(out * 0.9)


class ChainEngine(VoiceEngine):
    """Enchaîne plusieurs moteurs sur le même bloc (la taille de bloc est celle du premier)."""

    name = "chain"

    def __init__(self, settings: StreamSettings, engines: list[VoiceEngine], display_name: str, is_ai: bool):
        super().__init__(settings)
        self.engines = engines
        self.display_name = display_name
        self.is_ai = is_ai

    def configure(self, params: dict[str, Any]) -> None:
        for e in self.engines:
            e.configure(params)

    def process(self, block: np.ndarray) -> np.ndarray:
        for e in self.engines:
            block = e.process(block)
        return block

    def reset(self) -> None:
        for e in self.engines:
            e.reset()

    def close(self) -> None:
        for e in self.engines:
            e.close()

    @property
    def block_frames(self) -> int:
        return self.engines[0].block_frames

    @property
    def algorithmic_latency_s(self) -> float:
        first, rest = self.engines[0], self.engines[1:]
        # Les moteurs suivants traitent le bloc aussitôt : seul leur retard propre s'ajoute.
        return first.algorithmic_latency_s + sum(
            e.algorithmic_latency_s - e.block_frames / e.settings.sample_rate for e in rest
        )


def random_session_params(rng: np.random.Generator | None = None) -> dict[str, float]:
    """Paramètres d'anonymisation tirés au hasard (graine système, jamais enregistrée)."""
    rng = rng or np.random.default_rng(int.from_bytes(os.urandom(8), "little"))
    sign = 1.0 if rng.random() < 0.5 else -1.0
    return {
        "alpha": float(rng.uniform(0.72, 0.88)),
        "semitones": float(sign * rng.uniform(1.5, 3.0)),
        "formant_shift": float(rng.uniform(-1.0, 1.0)),
    }


def build_anonymizer(
    settings: StreamSettings, method: str, context: dict[str, Any], seed: int | None = None
) -> ChainEngine:
    rng = np.random.default_rng(seed) if seed is not None else None
    p = random_session_params(rng)
    shift = DSPEngine(settings)
    shift.configure({"pitch_mode": "relative", "semitones": p["semitones"], "formant_shift": p["formant_shift"]})
    if method == "ia":
        from voxshift.voice_engine.engines.llvc.engine import LLVCEngine

        llvc = LLVCEngine(
            settings, context["llvc_checkpoint"], context.get("llvc_sha256"), int(context.get("torch_threads", 0))
        )
        shift.configure({"semitones": p["semitones"] / 2, "formant_shift": p["formant_shift"] / 2})
        return ChainEngine(settings, [llvc, shift], "Anonymisation IA (LLVC + aléa)", True)
    mc = McAdamsEngine(settings)
    mc.configure({"alpha": p["alpha"]})
    return ChainEngine(settings, [mc, shift], "Anonymisation McAdams (non-IA)", False)
