"""Anonymisation, tatouage AudioSeal et registre d'audit."""

import json

import numpy as np
import pytest

from conftest import REPO, SR, harmonic_voice
from voxshift.voice_engine.base import StreamSettings, render_offline
from voxshift.voice_engine.engines.anonymizer import McAdamsEngine, build_anonymizer, random_session_params


def test_session_parameters_are_random_and_bounded():
    a, b = random_session_params(), random_session_params()
    assert a != b
    for p in (a, b):
        assert 0.72 <= p["alpha"] <= 0.88 and 1.5 <= abs(p["semitones"]) <= 3.0


def test_mcadams_moves_formants_and_keeps_signal():
    x = harmonic_voice(140.0, 2.0)
    e = McAdamsEngine(StreamSettings(SR, 40))
    e.configure({"alpha": 0.8})
    y = render_offline(e, x)
    assert len(y) == len(x) and np.isfinite(y).all()
    assert 0.3 < np.sqrt(np.mean(y**2)) / np.sqrt(np.mean(x**2)) < 3.0
    assert np.max(np.abs(y - x)) > 0.01  # le signal est réellement transformé


def test_two_sessions_sound_different():
    x = harmonic_voice(140.0, 1.5)
    s = StreamSettings(SR, 40)
    y1 = render_offline(build_anonymizer(s, "mcadams", {}, seed=1), x)
    y2 = render_offline(build_anonymizer(s, "mcadams", {}, seed=2), x)
    assert np.sqrt(np.mean((y1 - y2) ** 2)) > 0.01


def test_audit_log_detects_tampering(tmp_path):
    from voxshift.services.audit_service import AuditLog

    log = AuditLog(tmp_path / "audit.jsonl")
    for i in range(4):
        log.record("transformation_demarree", voix=f"v{i}", anonymisation=True)
    assert log.verify().ok and log.verify().entries == 4
    lines = (tmp_path / "audit.jsonl").read_text().splitlines()
    e = json.loads(lines[1])
    e["details"]["anonymisation"] = False  # falsification d'une entrée
    lines[1] = json.dumps(e, ensure_ascii=False)
    (tmp_path / "audit.jsonl").write_text("\n".join(lines) + "\n")
    r = log.verify()
    assert not r.ok and r.first_invalid == 2
    del lines[1]  # suppression d'une entrée
    (tmp_path / "audit.jsonl").write_text("\n".join(lines) + "\n")
    assert not log.verify().ok
    assert (log.export_csv(tmp_path / "a.csv")).read_text(encoding="utf-8").startswith("seq")


@pytest.mark.models
def test_ai_anonymisation_masks_identity(speech):
    import torch

    from voxshift.voice_engine.engines.openvoice.cloner import VoiceCloner

    torch.set_num_threads(3)
    from voxshift.audio.audio_io import read_wav

    other, _ = read_wav(REPO / "assets/samples/demo_voices_sp0307.wav", SR)
    cl = VoiceCloner(REPO / "models/base/openvoice_v2")
    ctx = {"llvc_checkpoint": REPO / "models/base/llvc/G_500000.pth"}
    s = StreamSettings(SR, 80)
    emb = lambda x: cl.embedding(np.tile(x, 3), SR)
    ea, eb = emb(speech), emb(other)
    aa = emb(render_offline(build_anonymizer(s, "ia", ctx), speech))
    ab = emb(render_offline(build_anonymizer(s, "ia", ctx), other))
    assert cl.similarity(ea, aa) < cl.similarity(ea, eb)  # plus loin de l'original qu'une autre personne
    assert cl.similarity(aa, ab) > cl.similarity(ea, eb) + 0.15  # deux personnes deviennent indiscernables


@pytest.mark.models
def test_watermark_survives_whatsapp_like_compression(tmp_path, speech):
    import shutil
    import subprocess

    from voxshift.audio.audio_io import read_wav, write_wav
    from voxshift.voice_engine.watermark import Watermarker

    if not (REPO / "models/base/audioseal/generator_base.pth").is_file():
        pytest.skip("AudioSeal absent")
    w = Watermarker(REPO / "models/base/audioseal")
    y = w.embed(speech, SR)
    assert not w.detect(speech, SR).watermarked and w.detect(y, SR).watermarked
    assert 10 * np.log10(np.mean(speech**2) / np.mean((y - speech) ** 2)) > 25  # marque discrète
    if shutil.which("ffmpeg"):
        write_wav(tmp_path / "a.wav", y, SR)
        subprocess.run(
            [
                "ffmpeg",
                "-y",
                "-loglevel",
                "error",
                "-i",
                str(tmp_path / "a.wav"),
                "-c:a",
                "libopus",
                "-b:a",
                "32k",
                str(tmp_path / "b.ogg"),
            ],
            check=True,
        )
        subprocess.run(
            [
                "ffmpeg",
                "-y",
                "-loglevel",
                "error",
                "-i",
                str(tmp_path / "b.ogg"),
                "-ar",
                "48000",
                str(tmp_path / "c.wav"),
            ],
            check=True,
        )
        assert w.detect(read_wav(tmp_path / "c.wav", SR)[0], SR).watermarked


def test_malicious_pickle_refused_by_restricted_loader(tmp_path):
    import os

    import torch

    from voxshift.core.exceptions import ModelSecurityError
    from voxshift.voice_engine.model_loader import restricted_torch_load

    class Evil:
        def __reduce__(self):
            return (os.system, ("echo PWNED > /tmp/voxshift_pwned2",))

    torch.save({"model": {"w": torch.zeros(1)}, "x": Evil()}, tmp_path / "e.pth")
    with pytest.raises(ModelSecurityError):
        restricted_torch_load(tmp_path / "e.pth", None, set())
    assert not os.path.exists("/tmp/voxshift_pwned2")
