"""Clonage sans entraînement (OpenVoice V2) : consentement, confidentialité, effet mesuré."""

import datetime as dt

import numpy as np
import pytest

from conftest import REPO, SR
from voxshift.core.exceptions import ConsentRequiredError, VoxShiftError

pytestmark = pytest.mark.models


@pytest.fixture
def app(home):
    if not (REPO / "models/base/openvoice_v2/checkpoint.pth").is_file():
        pytest.skip("OpenVoice V2 absent")
    from voxshift.app.application import VoxShiftApplication

    return VoxShiftApplication()


def _wav(name):
    from voxshift.audio.audio_io import read_wav

    return read_wav(REPO / "assets/samples" / name, SR)[0]


def test_clone_requires_consent_and_keeps_only_embedding(app):
    from voxshift.services.voice_service import Consent

    ref = _wav("demo_librispeech_1688.wav")
    with pytest.raises(ConsentRequiredError):
        app.voices.create_cloned_voice("Frère", ref, SR, None, "real-person")
    c = Consent("Personne test", dt.date.today().isoformat(), "test", "testeur")
    prof = app.voices.create_cloned_voice("Frère", ref, SR, c, "real-person")
    files = sorted(p.name for p in prof.directory.iterdir())
    assert files == ["embedding.pt", "profile.yaml"]  # aucun enregistrement conservé
    assert (prof.directory / "embedding.pt").stat().st_size < 10_000
    with pytest.raises(VoxShiftError):  # voix clonée : pas d'appel direct sur ce matériel
        app.select_voice(prof.id, blocking=True)


def test_clone_conversion_moves_timbre_toward_target(app):
    import torch

    from voxshift.services.voice_service import Consent
    from voxshift.voice_engine.model_loader import safe_torch_load

    ref, src = _wav("demo_librispeech_1688.wav"), _wav("demo_voices_sp0307.wav")
    prof = app.voices.create_cloned_voice(
        "Cible", ref, SR, Consent("Personne test", dt.date.today().isoformat(), "test", "t"), "real-person"
    )
    y = app.voices.clone_convert(prof, src, SR)
    assert len(y) == len(src) and np.isfinite(y).all()
    assert abs(np.sqrt(np.mean(y**2)) - np.sqrt(np.mean(src**2))) < 0.05
    from voxshift.services.voice_service import _cloner

    cl = _cloner(app.voices)
    tgt = safe_torch_load(prof.directory / "embedding.pt")
    sim_out = cl.similarity(cl.embedding(np.tile(y, 3), SR), tgt)
    sim_src = cl.similarity(cl.embedding(np.tile(src, 3), SR), tgt)
    assert sim_out > sim_src + 0.1, (sim_out, sim_src)
    assert isinstance(tgt, torch.Tensor)


def test_short_reference_is_rejected(app):
    from voxshift.core.exceptions import ModelError
    from voxshift.services.voice_service import Consent

    with pytest.raises(ModelError):
        app.voices.create_cloned_voice(
            "Court",
            _wav("demo_voices_sp0307.wav")[: SR * 2],
            SR,
            Consent("P", dt.date.today().isoformat(), "t", "t"),
            "real-person",
        )
