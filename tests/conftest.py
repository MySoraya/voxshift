"""Fixtures communes.

* Les tests ``pipewire`` créent un micro virtuel temporaire : ils ne s'exécutent
  que si ``VOXSHIFT_TEST_PIPEWIRE=1`` (accord explicite), et restaurent tout.
* Les tests ``models`` exigent les modèles téléchargés dans ``models/base``.
"""

from __future__ import annotations

import os
import shutil
from pathlib import Path

import numpy as np
import pytest

REPO = Path(__file__).resolve().parents[1]
SR = 48000


def pytest_collection_modifyitems(config, items):
    pw = os.environ.get("VOXSHIFT_TEST_PIPEWIRE") == "1"
    models_ok = (REPO / "models/base/hubert_base/pytorch_model.bin").is_file() and (
        REPO / "models/base/pretrained_v2/f0G40k.pth"
    ).is_file()
    for item in items:
        if "pipewire" in item.keywords and not pw:
            item.add_marker(pytest.mark.skip(reason="test PipeWire réel : définir VOXSHIFT_TEST_PIPEWIRE=1"))
        if "models" in item.keywords and not models_ok:
            item.add_marker(pytest.mark.skip(reason="modèles IA absents (voxshift-cli models download)"))


@pytest.fixture
def home(tmp_path, monkeypatch):
    """Racine VoxShift isolée (config et voix copiées, modèles liés en lecture)."""
    root = tmp_path / "vx"
    (root / "config").mkdir(parents=True)
    shutil.copy(REPO / "config/default.yaml", root / "config/default.yaml")
    shutil.copy(REPO / "config/models_manifest.yaml", root / "config/models_manifest.yaml")
    shutil.copytree(REPO / "config/voices", root / "config/voices")
    (root / "models").mkdir()
    if (REPO / "models/base").exists():
        (root / "models/base").symlink_to(REPO / "models/base")
    shutil.copytree(REPO / "assets", root / "assets")
    monkeypatch.setenv("VOXSHIFT_HOME", str(root))
    from voxshift.core import paths

    paths.set_root(root)
    yield root
    paths._paths = None


def harmonic_voice(f0: float = 140.0, seconds: float = 2.0, sr: int = SR, vibrato: float = 0.0) -> np.ndarray:
    """Signal voisé synthétique (harmoniques décroissantes + enveloppe de syllabes)."""
    t = np.arange(int(seconds * sr)) / sr
    f = f0 * (1 + vibrato * np.sin(2 * np.pi * 5 * t))
    phase = 2 * np.pi * np.cumsum(f) / sr
    x = sum((0.6 / k) * np.sin(k * phase) for k in range(1, 25) if k * f0 < sr / 2 - 1000)
    env = 0.5 + 0.5 * np.sin(2 * np.pi * 3 * t) ** 2
    return (0.3 * x * env / np.max(np.abs(x))).astype(np.float32)


@pytest.fixture
def speech() -> np.ndarray:
    from voxshift.audio.audio_io import read_wav

    p = REPO / "assets/samples/demo_librispeech_1688.wav"
    if not p.is_file():
        pytest.skip("extrait de parole absent")
    x, _ = read_wav(p, SR)
    return x
