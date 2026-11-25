"""Interface commune des moteurs de transformation vocale.

Un moteur traite le signal **en flux** : il reçoit des blocs de taille fixe
(``block_frames`` échantillons mono float32 à ``sample_rate`` Hz) et renvoie
un bloc de même taille. Il peut conserver un contexte interne (historique)
pour préserver la continuité entre blocs.

Honnêteté : chaque moteur déclare ``is_ai``. L'interface affiche clairement
« IA » ou « DSP (non-IA) » ; un moteur DSP ne doit jamais se présenter comme IA.
"""

from __future__ import annotations

import abc
from dataclasses import dataclass, field
from typing import Any

import numpy as np


@dataclass
class EngineAvailability:
    available: bool
    reason: str = ""
    missing: list[str] = field(default_factory=list)

    @classmethod
    def ok(cls) -> EngineAvailability:
        return cls(True, "")

    @classmethod
    def unavailable(cls, reason: str, missing: list[str] | None = None) -> EngineAvailability:
        return cls(False, reason, missing or [])


@dataclass
class StreamSettings:
    """Paramètres de flux communs fournis par le pipeline."""

    sample_rate: int = 48000
    block_ms: int = 250
    crossfade_ms: int = 50
    extra_context_ms: int = 1000

    @property
    def zc(self) -> int:
        """Nombre d'échantillons dans 10 ms."""
        return self.sample_rate // 100

    def _round10(self, ms: int) -> int:
        return max(1, round(ms / 10.0)) * self.zc

    @property
    def block_frames(self) -> int:
        return self._round10(self.block_ms)

    @property
    def crossfade_frames(self) -> int:
        return self._round10(self.crossfade_ms)

    @property
    def extra_frames(self) -> int:
        return self._round10(self.extra_context_ms)


class VoiceEngine(abc.ABC):
    """Moteur de transformation en flux."""

    #: identifiant technique (utilisé dans les profils)
    name: str = "base"
    #: libellé affiché
    display_name: str = "Moteur"
    #: True uniquement si la transformation repose réellement sur un modèle d'IA
    is_ai: bool = False

    def __init__(self, settings: StreamSettings):
        self.settings = settings

    # ----------------------------------------------------------- disponibilité
    @classmethod
    def availability(cls) -> EngineAvailability:
        return EngineAvailability.ok()

    # ------------------------------------------------------------- cycle de vie
    @abc.abstractmethod
    def configure(self, params: dict[str, Any]) -> None:
        """Applique les paramètres d'un profil (peut charger des modèles)."""

    def update_params(self, params: dict[str, Any]) -> None:
        """Mise à jour à chaud (hauteur, mélange…) sans recharger les modèles."""
        self.configure(params)

    @abc.abstractmethod
    def process(self, block: np.ndarray) -> np.ndarray:
        """Traite un bloc de ``block_frames`` échantillons et renvoie le même nombre."""

    def reset(self) -> None:  # noqa: B027 - crochet optionnel
        """Vide l'historique interne (début d'un nouveau flux)."""

    def warmup(self) -> None:
        """Exécute quelques blocs silencieux pour amorcer les noyaux de calcul."""
        silent = np.zeros(self.settings.block_frames, dtype=np.float32)
        for _ in range(2):
            self.process(silent)
        self.reset()

    def close(self) -> None:  # noqa: B027 - crochet optionnel
        """Libère les ressources."""

    # ------------------------------------------------------------- métadonnées
    @property
    def block_frames(self) -> int:
        return self.settings.block_frames

    @property
    def algorithmic_latency_s(self) -> float:
        """Retard introduit par l'algorithme lui-même (hors calcul et périphériques)."""
        return self.settings.block_frames / self.settings.sample_rate

    def describe(self) -> dict[str, Any]:
        return {"engine": self.name, "display_name": self.display_name, "is_ai": self.is_ai}


def render_offline(engine: VoiceEngine, audio: np.ndarray) -> np.ndarray:
    """Passe un enregistrement dans un moteur bloc par bloc (même code qu'en temps réel)
    et renvoie un signal aligné sur l'entrée (retard algorithmique compensé)."""
    sr = engine.settings.sample_rate
    n = engine.block_frames
    delay = max(0, round(engine.algorithmic_latency_s * sr) - n)
    total = len(audio) + delay + n
    total += (-total) % n
    x = np.zeros(total, dtype=np.float32)
    x[: len(audio)] = audio
    out = np.concatenate([engine.process(x[i : i + n]) for i in range(0, total, n)])
    return out[delay : delay + len(audio)].astype(np.float32)
