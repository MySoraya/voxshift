"""Lecture audio en flux vers un périphérique (micro virtuel ou écoute de contrôle)."""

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


class PlaybackSink(Protocol):
    def write(self, data: np.ndarray) -> None: ...
    def latency_s(self) -> float: ...
    def close(self) -> None: ...


SinkFactory = Callable[[], PlaybackSink]


class MemorySink:
    """Sortie de test : accumule les échantillons au rythme du temps réel."""

    def __init__(self, sample_rate: int = 48000, realtime: bool = True):
        self.sr = sample_rate
        self.realtime = realtime
        self.chunks: list[np.ndarray] = []
        self._t0: float | None = None
        self._n = 0
        self.lock = threading.Lock()

    def write(self, data: np.ndarray) -> None:
        if self._t0 is None:
            self._t0 = time.monotonic()
        with self.lock:
            self.chunks.append(np.asarray(data, dtype=np.float32).copy())
        self._n += len(data)
        if self.realtime:
            delay = self._t0 + self._n / self.sr - time.monotonic()
            if delay > 0:
                time.sleep(delay)

    def latency_s(self) -> float:
        return 0.0

    def close(self) -> None:
        pass

    def data(self) -> np.ndarray:
        with self.lock:
            return np.concatenate(self.chunks) if self.chunks else np.zeros(0, dtype=np.float32)


class PlaybackThread:
    """Vide un :class:`AudioRing` vers une sortie par fragments de 10 ms.

    Gestion des tampons : la lecture (re)démarre quand ``prebuffer`` échantillons
    sont disponibles. Sur sous-alimentation (le moteur n'a pas fourni à temps),
    du silence est écrit, ``underruns`` est incrémenté et la marge de
    pré-remplissage augmente de 20 ms (jusqu'à ``max_prebuffer``) : le système
    s'adapte automatiquement à une machine plus lente au prix d'un peu de latence.
    """

    def __init__(
        self,
        factory: SinkFactory,
        ring: AudioRing,
        prebuffer: int,
        fragment: int = 480,
        max_prebuffer: int | None = None,
        adaptive: bool = True,
        on_error: Callable[[Exception], None] | None = None,
        reconnect: bool = True,
        name: str = "audio-playback",
    ):
        self.factory = factory
        self.ring = ring
        self.prebuffer = int(prebuffer)
        self.base_prebuffer = int(prebuffer)
        self.max_prebuffer = int(max_prebuffer or prebuffer * 3 + 9600)
        self.fragment = fragment
        self.adaptive = adaptive
        self.on_error = on_error
        self.reconnect = reconnect
        self.name = name
        self.meter = LevelMeter()
        self.underruns = 0
        self.latency_s = 0.0
        self.frames_written = 0
        self.enabled = True
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        self._started = False

    def start(self) -> None:
        self._stop.clear()
        self._thread = threading.Thread(target=self._run, name=self.name, daemon=True)
        self._thread.start()

    def stop(self, timeout: float = 2.0) -> None:
        self._stop.set()
        self.ring.wake()
        if self._thread:
            self._thread.join(timeout)
        self._thread = None

    @property
    def running(self) -> bool:
        return bool(self._thread and self._thread.is_alive())

    def set_prebuffer(self, frames: int) -> None:
        self.prebuffer = self.base_prebuffer = int(frames)

    def _run(self) -> None:
        silence = np.zeros(self.fragment, dtype=np.float32)
        backoff = 0.5
        while not self._stop.is_set():
            try:
                sink = self.factory()
            except AudioBackendError as exc:
                if self.on_error:
                    self.on_error(exc)
                if not self.reconnect:
                    return
                self._stop.wait(backoff)
                backoff = min(backoff * 2, 5.0)
                continue
            backoff = 0.5
            self._started = False
            n = 0
            try:
                while not self._stop.is_set():
                    if not self._started:
                        if self.ring.level >= self.prebuffer:
                            self._started = True
                        else:
                            sink.write(silence)
                            continue
                    chunk = self.ring.read(self.fragment)
                    if chunk is None:
                        self.underruns += 1
                        self._started = False
                        if self.adaptive:
                            self.prebuffer = min(self.max_prebuffer, self.prebuffer + 960)
                        chunk = silence
                    if not self.enabled:
                        chunk = silence
                    self.meter.update(chunk)
                    sink.write(chunk)
                    self.frames_written += len(chunk)
                    n += 1
                    if n % 50 == 0:
                        self.latency_s = sink.latency_s()
            except AudioBackendError as exc:
                log.warning("Lecture interrompue (%s) : %s", self.name, exc.message)
                if self.on_error:
                    self.on_error(exc)
            finally:
                with contextlib.suppress(Exception):
                    sink.close()
            if not self.reconnect:
                return
            self._stop.wait(backoff)
