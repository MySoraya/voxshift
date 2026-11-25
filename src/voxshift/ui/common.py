"""Éléments d'interface partagés : pont d'évènements, tâches de fond, widgets, audio."""

from __future__ import annotations

import logging
import threading
import traceback
from collections.abc import Callable
from typing import Any, ClassVar

import numpy as np
from PySide6.QtCore import QObject, QRectF, QRunnable, Qt, QThreadPool, QTimer, Signal
from PySide6.QtGui import QColor, QPainter
from PySide6.QtWidgets import QFrame, QHBoxLayout, QLabel, QSizePolicy, QVBoxLayout, QWidget

from voxshift.core.events import Event, EventBus
from voxshift.ui.theme import palette

log = logging.getLogger(__name__)


# ------------------------------------------------------------------ évènements
class QtEventBridge(QObject):
    """Ré-émet les évènements du bus dans le thread graphique."""

    event = Signal(object)

    def __init__(self, bus: EventBus):
        super().__init__()
        self._token = bus.subscribe(EventBus.WILDCARD, self._forward)
        self._bus = bus

    def _forward(self, ev: Event) -> None:
        self.event.emit(ev)  # connexion en file d'attente (thread émetteur ≠ GUI)

    def close(self) -> None:
        self._bus.unsubscribe(self._token)


# ------------------------------------------------------------- tâches de fond
class _Signals(QObject):
    done = Signal(object)
    error = Signal(object)


class _Task(QRunnable):
    def __init__(self, fn: Callable[[], Any]):
        super().__init__()
        self.fn = fn
        self.signals = _Signals()

    def run(self) -> None:
        try:
            res = self.fn()
        except Exception as exc:
            log.debug("Tâche en erreur : %s", traceback.format_exc())
            self.signals.error.emit(exc)
            return
        self.signals.done.emit(res)


_tasks: set[_Task] = set()


def run_async(
    fn: Callable[[], Any],
    on_done: Callable[[Any], None] | None = None,
    on_error: Callable[[Exception], None] | None = None,
) -> None:
    """Exécute ``fn`` hors du thread graphique ; les rappels reviennent dans le thread graphique."""
    task = _Task(fn)
    _tasks.add(task)

    def finish_ok(res):
        _tasks.discard(task)
        if on_done:
            on_done(res)

    def finish_err(exc):
        _tasks.discard(task)
        if on_error:
            on_error(exc)
        else:
            log.error("Erreur en arrière-plan : %s", exc)

    task.signals.done.connect(finish_ok, Qt.QueuedConnection)
    task.signals.error.connect(finish_err, Qt.QueuedConnection)
    task.setAutoDelete(False)
    QThreadPool.globalInstance().start(task)


def error_text(exc: Exception) -> str:
    return exc.user_message() if hasattr(exc, "user_message") else str(exc)


# --------------------------------------------------------------------- widgets
class LevelMeter(QWidget):
    """Vumètre horizontal (−60 … 0 dBFS) avec crête."""

    def __init__(self, theme: str = "dark", parent=None):
        super().__init__(parent)
        self.setMinimumHeight(16)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
        self.rms_db = -120.0
        self.peak_db = -120.0
        self.c = palette(theme)

    def set_level(self, rms_db: float, peak_db: float) -> None:
        self.rms_db, self.peak_db = rms_db, peak_db
        self.update()

    @staticmethod
    def _pos(db: float) -> float:
        return float(np.clip((db + 60.0) / 60.0, 0.0, 1.0))

    def paintEvent(self, _):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        r = QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5)
        p.setPen(Qt.NoPen)
        p.setBrush(QColor(self.c["panel2"]))
        p.drawRoundedRect(r, 6, 6)
        w = r.width() * self._pos(self.rms_db)
        color = self.c["ok"] if self.rms_db < -12 else (self.c["warn"] if self.rms_db < -3 else self.c["error"])
        p.setBrush(QColor(color))
        p.drawRoundedRect(QRectF(r.left(), r.top(), w, r.height()), 6, 6)
        x = r.left() + r.width() * self._pos(self.peak_db)
        p.setBrush(QColor(self.c["text"]))
        p.drawRect(QRectF(x - 1, r.top(), 2, r.height()))
        p.end()


class StatCard(QFrame):
    """Carte titre / valeur / détail avec pastille d'état."""

    COLORS: ClassVar = {"ok": "ok", "warn": "warn", "error": "error", "info": "info", "idle": "muted"}

    def __init__(self, title: str, theme: str = "dark", parent=None):
        super().__init__(parent)
        self.setObjectName("card")
        self.c = palette(theme)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(16, 14, 16, 14)
        top = QHBoxLayout()
        self.dot = QLabel("●")
        self.title = QLabel(title)
        self.title.setProperty("muted", True)
        top.addWidget(self.dot)
        top.addWidget(self.title, 1)
        self.value = QLabel("—")
        self.value.setStyleSheet("font-size: 15pt; font-weight: 700;")
        self.value.setWordWrap(True)
        self.detail = QLabel("")
        self.detail.setProperty("muted", True)
        self.detail.setWordWrap(True)
        lay.addLayout(top)
        lay.addWidget(self.value)
        lay.addWidget(self.detail)
        self.extra = QVBoxLayout()
        lay.addLayout(self.extra)
        self.set_state("idle")

    def set(self, value: str, detail: str = "", state: str | None = None) -> None:
        self.value.setText(value)
        self.detail.setText(detail)
        if state:
            self.set_state(state)

    def set_state(self, state: str) -> None:
        key = self.COLORS.get(state, "muted")
        self.dot.setStyleSheet(f"color: {self.c[key]}; font-size: 12pt;")


class Banner(QFrame):
    def __init__(self, parent=None):
        super().__init__(parent)
        lay = QHBoxLayout(self)
        lay.setContentsMargins(14, 8, 14, 8)
        self.label = QLabel("")
        self.label.setWordWrap(True)
        lay.addWidget(self.label, 1)
        self.hide()

    def show_message(self, text: str, kind: str = "warn") -> None:
        self.setObjectName({"warn": "banner_warn", "active": "banner_active"}.get(kind, "banner_info"))
        self.setStyleSheet(self.styleSheet())  # force la ré-application du style
        self.style().unpolish(self)
        self.style().polish(self)
        self.label.setText(text)
        self.show()


def h1(text: str) -> QLabel:
    lab = QLabel(text)
    lab.setObjectName("h1")
    return lab


def h2(text: str) -> QLabel:
    lab = QLabel(text)
    lab.setObjectName("h2")
    return lab


def muted(text: str) -> QLabel:
    lab = QLabel(text)
    lab.setProperty("muted", True)
    lab.setWordWrap(True)
    return lab


# ------------------------------------------------------------------ audio UI
class AudioPlayer:
    """Lecture ponctuelle d'un tableau (préécoute) sur une sortie, sans bloquer l'interface."""

    def __init__(self):
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None

    @property
    def playing(self) -> bool:
        return bool(self._thread and self._thread.is_alive())

    def play(
        self, audio: np.ndarray, device: str | None, sr: int = 48000, on_end: Callable[[], None] | None = None
    ) -> None:
        from voxshift.audio.pulse_simple import PulsePlayback

        self.stop()
        self._stop.clear()
        data = np.asarray(audio, dtype=np.float32)

        def run():
            try:
                with PulsePlayback(device, sr, 1, 80, stream_name="VoxShift — préécoute") as pb:
                    for i in range(0, len(data), 960):
                        if self._stop.is_set():
                            pb.flush()
                            break
                        pb.write(data[i : i + 960])
                    else:
                        pb.drain()
            except Exception:
                log.exception("Lecture de la préécoute impossible")
            finally:
                if on_end:
                    on_end()

        self._thread = threading.Thread(target=run, name="preview-play", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()
        if self._thread:
            self._thread.join(timeout=1)


class Recorder:
    """Enregistrement court en mémoire (jamais écrit sur disque)."""

    def __init__(self):
        self.level_db = -120.0
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        self.audio: np.ndarray | None = None

    @property
    def recording(self) -> bool:
        return bool(self._thread and self._thread.is_alive())

    def record(self, device: str, seconds: float, on_done: Callable[[np.ndarray], None], sr: int = 48000) -> None:
        from voxshift.audio.pulse_simple import PulseCapture

        self._stop.clear()

        def run():
            chunks = []
            try:
                with PulseCapture(device, sr, 1, 480, stream_name="VoxShift — test micro") as cap:
                    for _ in range(int(seconds * 100)):
                        if self._stop.is_set():
                            break
                        x = cap.read(480)
                        chunks.append(x)
                        r = float(np.sqrt(np.mean(x * x)))
                        self.level_db = 20 * np.log10(r) if r > 1e-7 else -120.0
            except Exception:
                log.exception("Enregistrement impossible")
            self.audio = np.concatenate(chunks) if chunks else np.zeros(0, dtype=np.float32)
            on_done(self.audio)

        self._thread = threading.Thread(target=run, name="studio-record", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()


def repeat_timer(parent: QObject, ms: int, fn: Callable[[], None]) -> QTimer:
    t = QTimer(parent)
    t.timeout.connect(fn)
    t.start(ms)
    return t
