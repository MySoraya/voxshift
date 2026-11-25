"""Tampon circulaire audio thread-safe et mesures de niveau."""

from __future__ import annotations

import threading

import numpy as np


class AudioRing:
    """FIFO float32 mono à capacité fixe.

    * ``write`` n'est jamais bloquant : en cas de débordement, les plus anciens
      échantillons sont écrasés (compteur ``overruns``).
    * ``read(n)`` renvoie ``None`` s'il n'y a pas assez de données.
    """

    def __init__(self, capacity: int):
        self.capacity = int(capacity)
        self._buf = np.zeros(self.capacity, dtype=np.float32)
        self._start = 0
        self._size = 0
        self._cond = threading.Condition()
        self.overruns = 0
        self.dropped = 0

    @property
    def level(self) -> int:
        with self._cond:
            return self._size

    def clear(self) -> None:
        with self._cond:
            self._start = 0
            self._size = 0

    def write(self, data: np.ndarray) -> None:
        x = np.asarray(data, dtype=np.float32).reshape(-1)
        n = len(x)
        if n == 0:
            return
        with self._cond:
            if n >= self.capacity:
                self.dropped += self._size + n - self.capacity
                self.overruns += 1
                self._buf[:] = x[-self.capacity :]
                self._start, self._size = 0, self.capacity
            else:
                overflow = self._size + n - self.capacity
                if overflow > 0:
                    self._start = (self._start + overflow) % self.capacity
                    self._size -= overflow
                    self.dropped += overflow
                    self.overruns += 1
                end = (self._start + self._size) % self.capacity
                first = min(n, self.capacity - end)
                self._buf[end : end + first] = x[:first]
                if first < n:
                    self._buf[: n - first] = x[first:]
                self._size += n
            self._cond.notify_all()

    def read(self, n: int) -> np.ndarray | None:
        with self._cond:
            return self._read_locked(n)

    def _read_locked(self, n: int) -> np.ndarray | None:
        if self._size < n:
            return None
        first = min(n, self.capacity - self._start)
        out = np.empty(n, dtype=np.float32)
        out[:first] = self._buf[self._start : self._start + first]
        if first < n:
            out[first:] = self._buf[: n - first]
        self._start = (self._start + n) % self.capacity
        self._size -= n
        return out

    def wait_read(self, n: int, timeout: float) -> np.ndarray | None:
        """Attend jusqu'à ``timeout`` que ``n`` échantillons soient disponibles."""
        with self._cond:
            if self._size < n:
                self._cond.wait_for(lambda: self._size >= n, timeout=timeout)
            return self._read_locked(n)

    def wake(self) -> None:
        with self._cond:
            self._cond.notify_all()


class LevelMeter:
    """Niveau crête / RMS lissé (pour les vumètres)."""

    def __init__(self, decay: float = 0.85):
        self.decay = decay
        self.rms_db = -120.0
        self.peak_db = -120.0
        self.clip = False

    def update(self, x: np.ndarray) -> None:
        if x.size == 0:
            return
        peak = float(np.max(np.abs(x)))
        rms = float(np.sqrt(np.mean(x * x)))
        rms_db = 20 * np.log10(rms) if rms > 1e-7 else -120.0
        peak_db = 20 * np.log10(peak) if peak > 1e-7 else -120.0
        self.rms_db = (
            max(rms_db, self.rms_db * self.decay + rms_db * (1 - self.decay))
            if rms_db > self.rms_db
            else self.rms_db * self.decay + rms_db * (1 - self.decay)
        )
        self.peak_db = max(peak_db, self.peak_db - 1.5)
        self.clip = peak >= 0.999
