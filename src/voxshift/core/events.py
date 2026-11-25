"""Bus d'évènements thread-safe, indépendant de Qt.

Les services publient des évènements depuis n'importe quel thread (audio,
inférence, surveillance des périphériques). L'interface s'y abonne via un pont
Qt (``voxshift.ui.qt_bridge``) qui les ré-émet dans le thread graphique.
"""

from __future__ import annotations

import itertools
import logging
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

log = logging.getLogger(__name__)


class EventType:
    # Pipeline audio
    PIPELINE_STARTED = "pipeline.started"
    PIPELINE_STOPPED = "pipeline.stopped"
    PIPELINE_ERROR = "pipeline.error"
    PIPELINE_STATS = "pipeline.stats"
    BYPASS_CHANGED = "pipeline.bypass"
    # Périphériques
    DEVICES_CHANGED = "devices.changed"
    DEVICE_LOST = "devices.lost"
    DEVICE_RECOVERED = "devices.recovered"
    # Micro virtuel
    VMIC_CHANGED = "vmic.changed"
    # Moteur / voix
    ENGINE_LOADING = "engine.loading"
    ENGINE_READY = "engine.ready"
    ENGINE_ERROR = "engine.error"
    ENGINE_FALLBACK = "engine.fallback"
    VOICE_SELECTED = "voice.selected"
    VOICE_LIBRARY_CHANGED = "voice.library_changed"
    # Modèles
    MODEL_DOWNLOAD_PROGRESS = "model.download_progress"
    MODEL_DOWNLOAD_DONE = "model.download_done"
    # Divers
    CONFIG_CHANGED = "config.changed"
    PERFORMANCE = "perf.sample"


@dataclass(frozen=True)
class Event:
    type: str
    payload: dict[str, Any] = field(default_factory=dict)
    timestamp: float = field(default_factory=time.time)

    def get(self, key: str, default: Any = None) -> Any:
        return self.payload.get(key, default)


Callback = Callable[[Event], None]


class EventBus:
    """Publication/abonnement synchrone.

    Les abonnés sont appelés dans le thread de l'émetteur : ils doivent être
    rapides et ne jamais bloquer (le pont Qt se contente de mettre en file).
    Une exception levée par un abonné est journalisée sans interrompre les autres.
    """

    WILDCARD = "*"

    def __init__(self) -> None:
        self._lock = threading.RLock()
        self._subs: dict[str, dict[int, Callback]] = {}
        self._ids = itertools.count(1)

    def subscribe(self, event_type: str, callback: Callback) -> int:
        with self._lock:
            token = next(self._ids)
            self._subs.setdefault(event_type, {})[token] = callback
            return token

    def unsubscribe(self, token: int) -> None:
        with self._lock:
            for subs in self._subs.values():
                subs.pop(token, None)

    def publish(self, event_type: str, **payload: Any) -> Event:
        event = Event(event_type, payload)
        with self._lock:
            targets = list(self._subs.get(event_type, {}).values())
            targets += list(self._subs.get(self.WILDCARD, {}).values())
        for cb in targets:
            try:
                cb(event)
            except Exception:  # pragma: no cover - défensif
                log.exception("Abonné en erreur pour l'évènement %s", event_type)
        return event

    def clear(self) -> None:
        with self._lock:
            self._subs.clear()
