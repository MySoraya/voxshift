"""Capture audio en flux (micro physique ou source simulée)."""

from __future__ import annotations

import contextlib
import logging
import threading
import time
from collections.abc import Callable
from typing import Protocol

import numpy as np

from voxshift.audio.stream import AudioRing, LevelMeter
from voxshift.core.exceptions import AudioBackendError

log = logging.getLogger(__name__)


class CaptureSource(Protocol):
    def read(self, frames: int) -> np.ndarray: ...
    def latency_s(self) -> float: ...
    def close(self) -> None: ...


SourceFactory = Callable[[], CaptureSource]


class ArraySource:
    """Source de test : rejoue un tableau au rythme du temps réel (optionnel)."""

    def __init__(self, data: np.ndarray, sample_rate: int = 48000, realtime: bool = True, loop: bool = False):
        self.data = np.asarray(data, dtype=np.float32)
        self.sr = sample_rate
        self.realtime = realtime
        self.loop = loop
        self.pos = 0
        self._t0: float | None = None
        self.exhausted = threading.Event()

    def read(self, frames: int) -> np.ndarray:
        if self._t0 is None:
            self._t0 = time.monotonic()
        if self.pos >= len(self.data):
            if self.loop:
                self.pos = 0
            else:
                self.exhausted.set()
        chunk = self.data[self.pos : self.pos + frames]
        self.pos += frames
        if len(chunk) < frames:
            chunk = np.pad(chunk, (0, frames - len(chunk)))
        if self.realtime:
            due = self._t0 + self.pos / self.sr
            delay = due - time.monotonic()
            if delay > 0:
                time.sleep(delay)
        return chunk

    def latency_s(self) -> float:
        return 0.0

    def close(self) -> None:
        pass


class CaptureThread:
    """Lit la source par fragments de 10 ms et alimente un :class:`AudioRing`.

    En cas de perte du périphérique, tente de rouvrir la source avec un délai
    croissant (reconnexion) tant que le pipeline tourne.
    """

    def __init__(
        self,
        factory: SourceFactory,
        ring: AudioRing,
        fragment: int = 480,
        on_error: Callable[[Exception], None] | None = None,
        on_recovered: Callable[[], None] | None = None,
        reconnect: bool = True,
        tap: Callable[[np.ndarray], None] | None = None,
    ):
        self.factory = factory
        self.ring = ring
        self.fragment = fragment
        self.on_error = on_error
        self.on_recovered = on_recovered
        self.reconnect = reconnect
        self.tap = tap
        self.meter = LevelMeter()
        self.latency_s = 0.0
        self.frames_read = 0
        self.errors = 0
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        self._source: CaptureSource | None = None

    def start(self) -> None:
        self._stop.clear()
        self._thread = threading.Thread(target=self._run, name="audio-capture", daemon=True)
        self._thread.start()

    def stop(self, timeout: float = 2.0) -> None:
        self._stop.set()
        if self._thread:
            self._thread.join(timeout)
        self._thread = None

    @property
    def running(self) -> bool:
        return bool(self._thread and self._thread.is_alive())

    def _run(self) -> None:
        backoff = 0.5
        failed = False
        while not self._stop.is_set():
            try:
                self._source = self.factory()
            except AudioBackendError as exc:
                self.errors += 1
                if self.on_error and not failed:
                    self.on_error(exc)
                failed = True
                if not self.reconnect:
                    return
                self._stop.wait(backoff)
                backoff = min(backoff * 2, 5.0)
                continue
            if failed and self.on_recovered:
                self.on_recovered()
            failed, backoff = False, 0.5
            n = 0
            try:
                while not self._stop.is_set():
                    x = self._source.read(self.fragment)
                    if x.ndim == 2:
                        x = x.mean(axis=1).astype(np.float32)
                    self.meter.update(x)
                    if self.tap:
                        self.tap(x)
                    self.ring.write(x)
                    self.frames_read += len(x)
                    n += 1
                    if n % 50 == 0:
                        self.latency_s = self._source.latency_s()
            except AudioBackendError as exc:
                self.errors += 1
                failed = True
                log.warning("Capture interrompue : %s", exc.message)
                if self.on_error:
                    self.on_error(exc)
            finally:
                with contextlib.suppress(Exception):
                    self._source.close()
                self._source = None
            if not self.reconnect:
                return
            self._stop.wait(backoff)
