"""Mesure de l'utilisation CPU / RAM / GPU du processus VoxShift."""

from __future__ import annotations

import contextlib
import os
import shutil
import subprocess
import threading
import time
from dataclasses import dataclass

import psutil


@dataclass
class PerfSample:
    cpu_percent: float  # processus, en % d'un cœur × cœurs (normalisé 0-100 % machine)
    system_cpu_percent: float
    rss_mb: float
    system_ram_percent: float
    threads: int
    gpu: str = ""
    timestamp: float = 0.0


class PerformanceMonitor:
    def __init__(self, interval: float = 1.0):
        self.interval = interval
        self.proc = psutil.Process(os.getpid())
        self.proc.cpu_percent(None)
        psutil.cpu_percent(None)
        self.latest: PerfSample | None = None
        self.history: list[PerfSample] = []
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        self._listeners: list = []
        self._has_nvidia = bool(shutil.which("nvidia-smi"))

    def sample(self) -> PerfSample:
        ncpu = psutil.cpu_count() or 1
        mem = self.proc.memory_info().rss / 1e6
        gpu = ""
        if self._has_nvidia:
            try:
                gpu = subprocess.run(
                    ["nvidia-smi", "--query-gpu=utilization.gpu,memory.used", "--format=csv,noheader"],
                    capture_output=True,
                    text=True,
                    timeout=2,
                ).stdout.strip()
            except Exception:
                gpu = ""
        s = PerfSample(
            cpu_percent=self.proc.cpu_percent(None) / ncpu,
            system_cpu_percent=psutil.cpu_percent(None),
            rss_mb=mem,
            system_ram_percent=psutil.virtual_memory().percent,
            threads=self.proc.num_threads(),
            gpu=gpu,
            timestamp=time.time(),
        )
        self.latest = s
        self.history.append(s)
        if len(self.history) > 3600:
            del self.history[:600]
        return s

    def add_listener(self, cb) -> None:
        self._listeners.append(cb)

    def start(self) -> None:
        if self._thread:
            return
        self._stop.clear()
        self._thread = threading.Thread(target=self._run, name="perf-monitor", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()
        if self._thread:
            self._thread.join(timeout=2)
        self._thread = None

    def _run(self) -> None:
        while not self._stop.wait(self.interval):
            s = self.sample()
            for cb in list(self._listeners):
                with contextlib.suppress(Exception):
                    cb(s)
