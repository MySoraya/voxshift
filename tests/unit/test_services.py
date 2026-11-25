"""Convertisseur, voix et consentement, sécurité des modèles, téléchargement, mode distant, pipeline."""

import datetime as dt
import hashlib
import http.server
import os
import threading
import time
from pathlib import Path

import numpy as np
import pytest
import torch

from conftest import SR, harmonic_voice
from voxshift.audio.audio_pipeline import AudioPipeline, PipelineOptions
from voxshift.audio.capture import ArraySource
from voxshift.audio.playback import MemorySink
from voxshift.core.events import EventBus, EventType
from voxshift.core.exceptions import ConsentRequiredError, ModelIntegrityError, ModelSecurityError, PrivacyError
from voxshift.voice_engine.base import EngineAvailability, StreamSettings, VoiceEngine
from voxshift.voice_engine.converter import EngineSpec, VoiceConverter
from voxshift.voice_engine.model_loader import safe_torch_load
from voxshift.voice_engine.registry import EngineInfo, build_default_registry


class _Scale(VoiceEngine):
    name = "scale"
    display_name = "Échelle (test)"

    def configure(self, params):
        self.k = float(params.get("k", 1.0))
        self.delay = float(params.get("delay", 0.0))
        self.fail_after = int(params.get("fail_after", 0))
        self.calls = 0

    def process(self, block):
        self.calls += 1
        if self.fail_after and self.calls > self.fail_after:
            raise RuntimeError("panne simulée")
        if self.delay:
            time.sleep(self.delay)
        return block * self.k


def _registry():
    reg = build_default_registry()

    def fac(settings, params, ctx):
        e = _Scale(settings)
        e.configure(params)
        return e

    reg.register(EngineInfo("scale", "Échelle", False, fac, EngineAvailability.ok, default_block_ms=20))
    return reg


# ----------------------------------------------------------------- converter
def test_hot_swap_without_restart_and_events():
    bus, events = EventBus(), []
    bus.subscribe("*", lambda e: events.append(e.type))
    conv = VoiceConverter(_registry(), bus, SR)
    conv.load(EngineSpec("scale", {"k": 2.0}, {}, "a", "A"), blocking=True)
    x = np.ones(conv.block_frames, dtype=np.float32)
    assert np.allclose(conv.process(x), 2.0)
    conv.load(EngineSpec("scale", {"k": 3.0}, {}, "b", "B"), blocking=True)
    assert np.allclose(conv.process(x), 3.0)
    conv.update_params({"k": 0.5})
    assert np.allclose(conv.process(x), 0.5)
    assert EventType.ENGINE_READY in events


def test_fallback_on_engine_error_is_reported():
    bus, events = EventBus(), []
    bus.subscribe(EventType.ENGINE_FALLBACK, lambda e: events.append(e.get("reason")))
    conv = VoiceConverter(_registry(), bus, SR)
    fb = EngineSpec("scale", {"k": 5.0}, {}, "x", "repli")
    conv.load(EngineSpec("scale", {"fail_after": 3}, {}, "x", "X", fallback=fb), blocking=True)
    x = np.ones(conv.block_frames, dtype=np.float32)
    assert np.allclose(conv.process(x), 1.0)  # 3e appel (2 d'amorçage) : encore sain
    np.testing.assert_allclose(conv.process(x), x)  # bloc en erreur : voix originale, pas de silence
    assert events and np.allclose(conv.process(x), 5.0)


def test_fallback_when_too_slow_for_realtime():
    bus = EventBus()
    conv = VoiceConverter(_registry(), bus, SR, overload_seconds=0.15)
    fb = EngineSpec("scale", {"k": 7.0}, {}, "x", "repli")
    conv.load(EngineSpec("scale", {"delay": 0.03}, {}, "x", "lent", fallback=fb), blocking=True)  # 30 ms pour 20 ms
    x = np.ones(conv.block_frames, dtype=np.float32)
    for _ in range(12):
        conv.process(x)
    assert "trop lent" in conv.fallback_reason
    assert np.allclose(conv.process(x), 7.0)
    assert conv.processing_stats()["p50_ms"] >= 0


# ------------------------------------------------------------- voix/consent
def test_builtin_voices_load(home):
    from voxshift.app.application import VoxShiftApplication

    app = VoxShiftApplication()
    ids = {p.id for p in app.voices.list()}
    assert {"naturel-feminin", "dsp-feminin", "robotique", "original"} <= ids
    cats = set(app.voices.categories())
    assert {"Féminin", "Masculin", "Grave", "Aigu", "Robotique"} <= cats
    assert not app.voices.errors
    spec = app.voices.engine_spec(app.voices.get("dsp-grave"))
    assert spec.engine == "dsp" and spec.params["semitones"] == -5.0


def test_real_person_voice_requires_consent(home, tmp_path, monkeypatch):
    from voxshift.app.application import VoxShiftApplication
    from voxshift.services import voice_service as vs
    from voxshift.voice_engine.engines.rvc import synthesizer

    app = VoxShiftApplication()
    pth = tmp_path / "voix.pth"
    pth.write_bytes(b"x")

    class _Fake:
        if_f0, version, tgt_sr = True, "v2", 40000

    monkeypatch.setattr(synthesizer, "load_synthesizer", lambda p, sha256=None: _Fake())
    with pytest.raises(ConsentRequiredError):
        app.voices.import_rvc_model("Marie", "Naturel personnalisé", "", pth, None, "real-person")
    future = (dt.date.today() + dt.timedelta(days=3)).isoformat()
    with pytest.raises(ConsentRequiredError):
        app.voices.import_rvc_model(
            "Marie", "Naturel personnalisé", "", pth, vs.Consent("Marie", future, "appels", "moi"), "real-person"
        )
    ok = vs.Consent("Marie D.", dt.date.today().isoformat(), "appels familiaux", "Soraya")
    prof = app.voices.import_rvc_model("Marie", "Naturel personnalisé", "test", pth, ok, "real-person")
    assert prof.consent.subject_name == "Marie D." and (prof.directory / "profile.yaml").is_file()
    # Une fiche altérée (consentement retiré) rend la voix inutilisable
    prof.consent = None
    with pytest.raises(ConsentRequiredError):
        app.voices.engine_spec(prof)
    app.voices.delete_user_voice(prof.id)
    assert prof.id not in app.voices.profiles


def test_remote_mode_needs_explicit_privacy_consent(home):
    from voxshift.app.application import VoxShiftApplication

    app = VoxShiftApplication()
    app.store.config.engine.mode = "remote"
    with pytest.raises(PrivacyError):
        app.select_voice("feminin-haute-fidelite", blocking=True)


# -------------------------------------------------------------- modèles
class _Evil:
    def __reduce__(self):
        return (os.system, ("echo PWNED > /tmp/voxshift_pwned",))


def test_malicious_checkpoint_is_refused(tmp_path):
    p = tmp_path / "evil.pth"
    torch.save({"weight": {"a": torch.zeros(1)}, "x": _Evil()}, p)
    with pytest.raises(ModelSecurityError):
        safe_torch_load(p)
    assert not Path("/tmp/voxshift_pwned").exists()


def test_checksum_mismatch_is_refused(tmp_path):
    p = tmp_path / "ok.pth"
    torch.save({"weight": {"a": torch.ones(2)}}, p)
    assert torch.equal(safe_torch_load(p)["weight"]["a"], torch.ones(2))
    with pytest.raises(ModelIntegrityError):
        safe_torch_load(p, expected_sha256="0" * 64)


def test_model_download_resume_and_verify(tmp_path):
    from voxshift.voice_engine.model_manager import ModelManager

    payload = os.urandom(300_000)
    served = tmp_path / "srv"
    served.mkdir()
    (served / "m.bin").write_bytes(payload)

    class H(http.server.SimpleHTTPRequestHandler):
        def __init__(self, *a, **k):
            super().__init__(*a, directory=str(served), **k)

        def log_message(self, *a):
            pass

        def do_GET(self):  # support minimal de Range (reprise)
            rng = self.headers.get("Range")
            if rng:
                start = int(rng.split("=")[1].split("-")[0])
                self.send_response(206)
                self.send_header("Content-Length", str(len(payload) - start))
                self.end_headers()
                self.wfile.write(payload[start:])
            else:
                super().do_GET()

    srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), H)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    url = f"http://127.0.0.1:{srv.server_address[1]}/m.bin"
    sha = hashlib.sha256(payload).hexdigest()
    man = tmp_path / "man.yaml"
    man.write_text(
        f"models:\n  t:\n    title: T\n    required: true\n    license: MIT\n    files:\n"
        f"      - {{path: x/m.bin, url: '{url}', size: {len(payload)}, sha256: {sha}}}\n"
    )
    mm = ModelManager(man, tmp_path / "models")
    (tmp_path / "models/x").mkdir(parents=True)
    (tmp_path / "models/x/m.bin.part").write_bytes(payload[:100_000])  # téléchargement interrompu
    assert not mm.is_installed("t")
    mm.download("t")
    assert mm.status("t", verify=True).verified is True
    srv.shutdown()


# ---------------------------------------------------------------- distant
def test_remote_engine_roundtrip_and_auth():
    from voxshift.app.config import PrivacyConfig, RemoteConfig
    from voxshift.core.exceptions import RemoteEngineError
    from voxshift.remote.server import InferenceServer
    from voxshift.voice_engine.engines.remote import RemoteEngine

    srv = InferenceServer(("127.0.0.1", 0), "secret-token-123")
    srv.make_engine = lambda hello: _ScaleFactory(hello)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    port = srv.server_address[1]
    settings = StreamSettings(SR, 20)
    eng = RemoteEngine(
        settings,
        RemoteConfig(port=port, token="secret-token-123"),
        {"profile_id": "x"},
        PrivacyConfig(allow_remote_audio=True),
    )
    eng.configure({})
    x = np.linspace(-0.5, 0.5, eng.block_frames).astype(np.float32)
    np.testing.assert_allclose(eng.process(x), x * 2, atol=1e-6)
    eng.close()
    bad = RemoteEngine(
        settings, RemoteConfig(port=port, token="mauvais-jeton-xx"), {}, PrivacyConfig(allow_remote_audio=True)
    )
    with pytest.raises(RemoteEngineError):
        bad.configure({})
    with pytest.raises(PrivacyError):
        RemoteEngine(
            settings, RemoteConfig(port=port, token="secret-token-123"), {}, PrivacyConfig(allow_remote_audio=False)
        )
    srv.shutdown()
    srv.server_close()


def _ScaleFactory(hello):
    e = _Scale(StreamSettings(int(hello["sample_rate"]), int(hello["block_ms"])))
    e.configure({"k": 2.0})
    return e


# ---------------------------------------------------------------- pipeline
def _run_pipeline(engine_spec, x, bypass_at=None):
    bus = EventBus()
    conv = VoiceConverter(_registry(), bus, SR)
    conv.load(engine_spec, blocking=True)
    pipe = AudioPipeline(conv, bus, PipelineOptions(noise_gate_db=-100.0, highpass_hz=0.0, safety_ms=40))
    src = ArraySource(np.concatenate([x, np.zeros(SR // 2, dtype=np.float32)]), SR, realtime=True)
    sink = MemorySink(SR, realtime=True)
    pipe.start(lambda: src, lambda: sink, None)
    if bypass_at:
        time.sleep(bypass_at)
        pipe.set_bypass(True)
    src.exhausted.wait(timeout=10)
    time.sleep(0.3)
    stats = pipe.stats()
    pipe.stop()
    return sink.data(), stats


def test_pipeline_end_to_end_with_dsp():
    x = harmonic_voice(140.0, 2.0)
    y, st = _run_pipeline(EngineSpec("dsp", {"semitones": 12.0}, {}, "t", "t"), x)
    assert st.blocks > 30 and st.underruns <= 2
    v = y[np.abs(y) > 1e-4]
    assert v.size > SR
    f0 = np.median(
        [
            f
            for f in __import__("voxshift.voice_engine.dsp_utils", fromlist=["x"]).yin_f0(
                __import__("voxshift.voice_engine.dsp_utils", fromlist=["x"]).resample(v, SR, 16000), 16000, 160
            )
            if f > 0
        ]
    )
    assert abs(f0 - 280.0) / 280.0 < 0.05
    assert st.est_latency_ms > 0


def test_pipeline_bypass_sends_original_voice():
    x = harmonic_voice(140.0, 2.0)
    y, st = _run_pipeline(EngineSpec("scale", {"k": 0.0}, {}, "t", "t"), x, bypass_at=0.8)
    assert st.bypass
    assert np.sqrt(np.mean(y[: int(0.5 * SR)] ** 2)) < 1e-3  # transformé (= silence ici)
    assert np.sqrt(np.mean(y[int(1.3 * SR) : int(2.0 * SR)] ** 2)) > 0.03  # voix originale après bascule
