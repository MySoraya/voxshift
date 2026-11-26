"""Registre des moteurs — point d'extension pour de nouveaux modèles vocaux.

Ajouter un moteur sans modifier l'application :

* **paquet Python** : déclarer un point d'entrée ``voxshift.engines`` dans son
  ``pyproject.toml`` (``mon_moteur = "mon_paquet.module:MonMoteur"``) ;
* **fichier local** : déposer un module dans ``plugins/`` définissant une ou
  plusieurs sous-classes de :class:`~voxshift.voice_engine.base.VoiceEngine`
  et une fonction ``register(registry)``.

Une fabrique reçoit ``(settings, params, context)`` et renvoie un moteur prêt.
"""

from __future__ import annotations

import importlib.metadata
import importlib.util
import logging
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from voxshift.voice_engine.base import EngineAvailability, StreamSettings, VoiceEngine

log = logging.getLogger(__name__)

EngineFactory = Callable[[StreamSettings, dict[str, Any], dict[str, Any]], VoiceEngine]


@dataclass
class EngineInfo:
    name: str
    display_name: str
    is_ai: bool
    factory: EngineFactory
    availability: Callable[[], EngineAvailability]
    default_block_ms: int = 250
    description: str = ""
    origin: str = "builtin"
    realtime: bool = True  # False : moteur utilisable seulement hors ligne (fichiers)


class EngineRegistry:
    def __init__(self) -> None:
        self._engines: dict[str, EngineInfo] = {}

    def register(self, info: EngineInfo) -> None:
        if info.name in self._engines:
            log.warning("Moteur %s déjà enregistré : remplacé par %s", info.name, info.origin)
        self._engines[info.name] = info

    def get(self, name: str) -> EngineInfo | None:
        return self._engines.get(name)

    def names(self) -> list[str]:
        return sorted(self._engines)

    def all(self) -> list[EngineInfo]:
        return [self._engines[n] for n in self.names()]

    # ---------------------------------------------------------------- plugins
    def load_entry_points(self) -> None:
        try:
            eps = importlib.metadata.entry_points(group="voxshift.engines")
        except Exception:  # pragma: no cover
            return
        for ep in eps:
            try:
                obj = ep.load()
                self._register_object(obj, origin=f"entry-point:{ep.name}")
            except Exception:
                log.exception("Échec du chargement du moteur externe %s", ep.name)

    def load_plugins_dir(self, directory: Path) -> None:
        if not directory.is_dir():
            return
        for path in sorted(directory.glob("*.py")):
            if path.name.startswith("_"):
                continue
            try:
                spec = importlib.util.spec_from_file_location(f"voxshift_plugin_{path.stem}", path)
                assert spec and spec.loader
                module = importlib.util.module_from_spec(spec)
                spec.loader.exec_module(module)
                if hasattr(module, "register"):
                    module.register(self)
                log.info("Extension chargée : %s", path.name)
            except Exception:
                log.exception("Extension invalide ignorée : %s", path.name)

    def _register_object(self, obj: Any, origin: str) -> None:
        if isinstance(obj, EngineInfo):
            obj.origin = origin
            self.register(obj)
        elif isinstance(obj, type) and issubclass(obj, VoiceEngine):
            cls = obj

            def factory(settings, params, context, _cls=cls):
                eng = _cls(settings)
                eng.configure(params)
                return eng

            self.register(EngineInfo(cls.name, cls.display_name, cls.is_ai, factory, cls.availability, origin=origin))
        elif callable(obj):
            obj(self)


def build_default_registry() -> EngineRegistry:
    """Moteurs intégrés : passthrough, dsp, llvc, rvc, remote."""
    from voxshift.voice_engine.engines.dsp import DSPEngine, PassthroughEngine

    reg = EngineRegistry()

    def passthrough_factory(settings, params, context):
        eng = PassthroughEngine(settings)
        eng.configure(params)
        return eng

    def dsp_factory(settings, params, context):
        eng = DSPEngine(settings)
        eng.configure(params)
        return eng

    def rvc_factory(settings, params, context):
        from voxshift.voice_engine.engines.rvc.engine import RVCEngine

        paths = context["rvc_paths"]
        eng = RVCEngine(settings, paths, torch_threads=int(context.get("torch_threads", 0)))
        eng.configure(params)
        return eng

    def rvc_availability():
        from voxshift.voice_engine.engines.rvc.engine import RVCEngine

        return RVCEngine.availability()

    def llvc_factory(settings, params, context):
        from voxshift.voice_engine.engines.llvc.engine import LLVCEngine

        eng = LLVCEngine(
            settings,
            context["llvc_checkpoint"],
            context.get("llvc_sha256"),
            torch_threads=int(context.get("torch_threads", 0)),
        )
        eng.configure(params)
        return eng

    def llvc_availability():
        try:
            import torch  # noqa: F401
        except Exception:
            return EngineAvailability.unavailable("PyTorch n'est pas installé.", ["torch"])
        return EngineAvailability.ok()

    def remote_factory(settings, params, context):
        from voxshift.voice_engine.engines.remote import RemoteEngine

        eng = RemoteEngine(settings, context["remote"], context.get("profile_payload", {}))
        eng.configure(params)
        return eng

    def remote_availability():
        from voxshift.voice_engine.engines.remote import RemoteEngine

        return RemoteEngine.availability()

    reg.register(
        EngineInfo(
            "passthrough",
            "Voix originale",
            False,
            passthrough_factory,
            EngineAvailability.ok,
            default_block_ms=20,
            description="Aucune transformation.",
        )
    )
    reg.register(
        EngineInfo(
            "dsp",
            "DSP (non-IA)",
            False,
            dsp_factory,
            EngineAvailability.ok,
            default_block_ms=40,
            description="Décalage de hauteur et de formants par vocodeur de phase. Rapide, moins naturel.",
        )
    )
    reg.register(
        EngineInfo(
            "rvc",
            "RVC v2 (IA)",
            True,
            rvc_factory,
            rvc_availability,
            default_block_ms=250,
            description="Conversion vocale neuronale RVC (HuBERT + RMVPE + NSF-HiFiGAN).",
        )
    )
    reg.register(
        EngineInfo(
            "llvc",
            "LLVC (IA temps réel)",
            True,
            llvc_factory,
            llvc_availability,
            default_block_ms=80,
            description="Conversion neuronale à faible latence conçue pour le CPU (une voix cible féminine).",
        )
    )

    def anon_factory(method):
        def factory(settings, params, context):
            from voxshift.voice_engine.engines.anonymizer import build_anonymizer

            return build_anonymizer(settings, method, context, params.get("seed"))

        return factory

    def openvoice_factory(settings, params, context):
        from voxshift.core.exceptions import EngineUnavailableError

        raise EngineUnavailableError(
            "Les voix clonées ne fonctionnent qu'en conversion de fichiers sur cet ordinateur.",
            hint="Bibliothèque vocale > « Convertir… », ou voxshift-cli clone convert.",
        )

    reg.register(
        EngineInfo(
            "anon-ia",
            "Anonymisation IA",
            True,
            anon_factory("ia"),
            llvc_availability,
            default_block_ms=80,
            description="Tous les locuteurs deviennent une même voix, avec un aléa propre à chaque session.",
        )
    )
    reg.register(
        EngineInfo(
            "anon-mcadams",
            "Anonymisation McAdams (non-IA)",
            False,
            anon_factory("mcadams"),
            EngineAvailability.ok,
            default_block_ms=40,
            description="Déformation des formants (coefficient de McAdams) et de la hauteur, aléatoire par session.",
        )
    )
    reg.register(
        EngineInfo(
            "openvoice",
            "OpenVoice V2 (IA, fichiers)",
            True,
            openvoice_factory,
            EngineAvailability.ok,
            default_block_ms=1000,
            realtime=False,
            description="Clonage de timbre sans entraînement à partir d'un court extrait (consentement requis).",
        )
    )
    reg.register(
        EngineInfo(
            "remote",
            "Serveur distant (IA)",
            True,
            remote_factory,
            remote_availability,
            default_block_ms=250,
            description="Délègue l'inférence à un serveur VoxShift (GPU) que vous contrôlez.",
        )
    )
    return reg
