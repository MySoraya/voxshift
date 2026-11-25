"""Journalisation de VoxShift.

Règles de confidentialité appliquées ici :
* aucune donnée audio n'est jamais écrite dans les journaux : tout argument de
  type ``bytes``/``bytearray``/``memoryview``/tableau numpy/tenseur est remplacé
  par un marqueur ``<données audio masquées>`` ;
* les messages trop longs sont tronqués ;
* les journaux restent locaux (dossier ``logs/``), avec rotation.
"""

from __future__ import annotations

import collections
import contextlib
import logging
import logging.handlers
import threading
from collections.abc import Callable
from pathlib import Path

REDACTED = "<données audio masquées>"
MAX_MESSAGE_LEN = 2000
LOG_FORMAT = "%(asctime)s %(levelname)-7s %(threadName)-14s %(name)s: %(message)s"


def _is_sensitive(value: object) -> bool:
    if isinstance(value, (bytes, bytearray, memoryview)):
        return True
    cls = type(value)
    mod = getattr(cls, "__module__", "") or ""
    if mod.startswith("numpy") and cls.__name__ == "ndarray":
        return True
    return mod.startswith("torch") and cls.__name__ in {"Tensor", "Parameter"}


class PrivacyFilter(logging.Filter):
    """Masque les données audio et tronque les messages."""

    def filter(self, record: logging.LogRecord) -> bool:
        if record.args:
            if isinstance(record.args, dict):
                record.args = {k: (REDACTED if _is_sensitive(v) else v) for k, v in record.args.items()}
            else:
                record.args = tuple(REDACTED if _is_sensitive(a) else a for a in record.args)
        if _is_sensitive(record.msg):
            record.msg = REDACTED
            record.args = ()
        try:
            text = record.getMessage()
        except Exception:
            return True
        if len(text) > MAX_MESSAGE_LEN:
            record.msg = text[:MAX_MESSAGE_LEN] + " …[tronqué]"
            record.args = ()
        return True


class MemoryLogHandler(logging.Handler):
    """Conserve les N derniers enregistrements pour l'écran Diagnostic."""

    def __init__(self, capacity: int = 2000):
        super().__init__()
        self.records: collections.deque[str] = collections.deque(maxlen=capacity)
        self._listeners: list[Callable[[str, int], None]] = []
        self._lock_l = threading.Lock()

    def emit(self, record: logging.LogRecord) -> None:
        try:
            line = self.format(record)
        except Exception:  # pragma: no cover
            return
        self.records.append(line)
        with self._lock_l:
            listeners = list(self._listeners)
        for cb in listeners:
            with contextlib.suppress(Exception):  # un écouteur défaillant ne bloque pas les journaux
                cb(line, record.levelno)

    def add_listener(self, cb: Callable[[str, int], None]) -> None:
        with self._lock_l:
            self._listeners.append(cb)

    def remove_listener(self, cb: Callable[[str, int], None]) -> None:
        with self._lock_l:
            if cb in self._listeners:
                self._listeners.remove(cb)

    def errors(self) -> list[str]:
        return [r for r in self.records if " ERROR " in r or " CRITICAL" in r or " WARNING " in r]


_memory_handler: MemoryLogHandler | None = None


def setup_logging(logs_dir: Path | None, level: str | int = "INFO", console: bool = True) -> MemoryLogHandler:
    """Configure la journalisation racine (idempotent)."""
    global _memory_handler
    root = logging.getLogger()
    if isinstance(level, str):
        level = getattr(logging, level.upper(), logging.INFO)
    root.setLevel(level)
    for h in list(root.handlers):
        if getattr(h, "_voxshift", False):
            root.removeHandler(h)
    fmt = logging.Formatter(LOG_FORMAT)
    privacy = PrivacyFilter()

    handlers: list[logging.Handler] = []
    if logs_dir is not None:
        logs_dir.mkdir(parents=True, exist_ok=True)
        fh = logging.handlers.RotatingFileHandler(
            logs_dir / "voxshift.log", maxBytes=2_000_000, backupCount=5, encoding="utf-8"
        )
        handlers.append(fh)
    if console:
        handlers.append(logging.StreamHandler())
    _memory_handler = MemoryLogHandler()
    handlers.append(_memory_handler)
    for h in handlers:
        h.setFormatter(fmt)
        h.addFilter(privacy)
        h._voxshift = True  # type: ignore[attr-defined]
        root.addHandler(h)
    # Bibliothèques bavardes
    for noisy in ("PIL", "matplotlib", "urllib3", "numba"):
        logging.getLogger(noisy).setLevel(logging.WARNING)
    return _memory_handler


def get_memory_handler() -> MemoryLogHandler | None:
    return _memory_handler
