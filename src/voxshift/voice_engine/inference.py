"""Détection du matériel d'inférence (CPU / GPU NVIDIA / ROCm / ONNX Runtime)."""

from __future__ import annotations

import contextlib
import logging
import os
import shutil
import subprocess
from dataclasses import dataclass, field

log = logging.getLogger(__name__)


@dataclass
class InferenceHardware:
    torch_available: bool = False
    torch_version: str = ""
    cuda_available: bool = False
    cuda_device: str = ""
    rocm: bool = False
    cpu_threads: int = 1
    physical_cores: int = 1
    cpu_flags: list[str] = field(default_factory=list)
    onnxruntime_providers: list[str] = field(default_factory=list)
    nvidia_smi: str = ""

    @property
    def best_device(self) -> str:
        return "cuda" if self.cuda_available else "cpu"

    def summary(self) -> str:
        gpu = self.cuda_device if self.cuda_available else "aucun GPU CUDA"
        return f"PyTorch {self.torch_version or 'absent'} · {gpu} · {self.physical_cores} cœurs / {self.cpu_threads} threads"


def detect_hardware() -> InferenceHardware:
    hw = InferenceHardware()
    hw.cpu_threads = os.cpu_count() or 1
    try:
        import psutil

        hw.physical_cores = psutil.cpu_count(logical=False) or hw.cpu_threads
    except Exception:
        hw.physical_cores = hw.cpu_threads
    try:
        with open("/proc/cpuinfo", encoding="utf-8") as f:
            for line in f:
                if line.startswith("flags"):
                    flags = set(line.split(":", 1)[1].split())
                    hw.cpu_flags = sorted(flags & {"avx", "avx2", "avx512f", "fma", "sse4_2", "f16c"})
                    break
    except OSError:
        pass
    try:
        import torch

        hw.torch_available = True
        hw.torch_version = torch.__version__
        hw.cuda_available = bool(torch.cuda.is_available())
        hw.rocm = bool(getattr(torch.version, "hip", None))
        if hw.cuda_available:
            hw.cuda_device = torch.cuda.get_device_name(0)
    except Exception:
        pass
    try:
        import onnxruntime as ort

        hw.onnxruntime_providers = list(ort.get_available_providers())
    except Exception:
        pass
    if shutil.which("nvidia-smi"):
        with contextlib.suppress(Exception):
            hw.nvidia_smi = subprocess.run(
                ["nvidia-smi", "--query-gpu=name,memory.total,driver_version", "--format=csv,noheader"],
                capture_output=True,
                text=True,
                timeout=5,
            ).stdout.strip()
    return hw


def recommended_torch_threads(hw: InferenceHardware) -> int:
    """Laisse un cœur physique libre pour l'audio, l'interface et le navigateur (appel WebRTC).

    Mesuré sur Ryzen 5 7520U : LLVC est plus rapide avec 3 threads qu'avec 4 ou 8
    (l'hyper-threading dégrade fortement les convolutions).
    """
    return max(1, min(hw.physical_cores - 1, hw.cpu_threads - 1)) if hw.physical_cores > 1 else 1


def configure_torch(threads: int = 0) -> int:
    import torch

    hw = detect_hardware()
    n = threads if threads > 0 else recommended_torch_threads(hw)
    torch.set_num_threads(n)
    with contextlib.suppress(RuntimeError):  # déjà fixé par un appel précédent
        torch.set_num_interop_threads(1)
    log.info("PyTorch : %d threads de calcul (%s)", n, hw.summary())
    return n
