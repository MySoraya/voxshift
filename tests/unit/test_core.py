import logging

import numpy as np

from voxshift.app.config import ConfigStore, config_from_dict
from voxshift.audio.stream import AudioRing
from voxshift.core.events import EventBus
from voxshift.core.logging import REDACTED, PrivacyFilter


# ------------------------------------------------------------------ config
def test_defaults_load(home):
    store = ConfigStore(home / "config/default.yaml", home / "config/user.yaml")
    c = store.config
    assert c.audio.sample_rate == 48000
    assert c.virtual_mic.source_name == "voxshift_mic"
    assert c.privacy.allow_remote_audio is False  # jamais d'envoi distant par défaut
    assert c.engine.f0_method == "rmvpe"


def test_user_override_and_save_only_diff(home):
    store = ConfigStore(home / "config/default.yaml", home / "config/user.yaml")
    store.update("audio", input_gain_db=3.5, input_device="alsa_input.test")
    text = (home / "config/user.yaml").read_text()
    assert "input_gain_db: 3.5" in text and "sample_rate" not in text
    again = ConfigStore(home / "config/default.yaml", home / "config/user.yaml")
    assert again.config.audio.input_gain_db == 3.5
    assert again.config.audio.input_device == "alsa_input.test"


def test_invalid_values_fall_back(caplog):
    c = config_from_dict(
        {
            "audio": {"sample_rate": 12345, "noise_gate_db": "abc", "bogus": 1},
            "engine": {"rms_mix_rate": 7, "mode": "cloud", "block_ms": 300},
            "nope": {},
        }
    )
    assert c.audio.sample_rate == 48000
    assert c.audio.noise_gate_db == -55.0
    assert c.engine.rms_mix_rate == 0.25
    assert c.engine.mode == "local"
    assert c.engine.block_ms == 300


def test_corrupted_user_config_does_not_crash(home):
    (home / "config/user.yaml").write_text("audio: [unclosed")
    store = ConfigStore(home / "config/default.yaml", home / "config/user.yaml")
    assert store.config.audio.sample_rate == 48000


# ------------------------------------------------------------------ events
def test_event_bus_publish_wildcard_unsubscribe():
    bus = EventBus()
    got, allg = [], []
    tok = bus.subscribe("a", lambda e: got.append(e.get("x")))
    bus.subscribe("*", lambda e: allg.append(e.type))
    bus.subscribe("a", lambda e: 1 / 0)  # un abonné défaillant n'arrête pas les autres
    bus.publish("a", x=1)
    bus.unsubscribe(tok)
    bus.publish("a", x=2)
    assert got == [1] and allg == ["a", "a"]


# ------------------------------------------------------------------ ring
def test_ring_buffer_fifo_and_overflow():
    r = AudioRing(10)
    r.write(np.arange(6, dtype=np.float32))
    assert r.level == 6
    np.testing.assert_array_equal(r.read(4), [0, 1, 2, 3])
    r.write(np.arange(10, 18, dtype=np.float32))  # 2 + 8 = 10 : plein, pas de perte
    assert r.level == 10 and r.overruns == 0
    r.write(np.array([99, 100], dtype=np.float32))  # débordement : les plus anciens sont perdus
    assert r.overruns == 1 and r.dropped == 2
    out = r.read(10)
    assert out[-1] == 100 and out[0] == 10
    assert r.read(1) is None
    assert r.wait_read(1, timeout=0.05) is None


# ------------------------------------------------------------------ privacy
def test_logs_never_contain_audio():
    rec = logging.LogRecord("t", logging.INFO, __file__, 1, "bloc %s %s", (np.zeros(10), b"\x00\x01"), None)
    PrivacyFilter().filter(rec)
    assert rec.getMessage() == f"bloc {REDACTED} {REDACTED}"


# ------------------------------------------------------------------ console
def test_console_windows_cp1252_does_not_crash_on_arrows(monkeypatch):
    """Régression : sous Windows (console cp1252), afficher « → » faisait planter la commande."""
    import io
    import sys

    from voxshift.core.console import configure_console

    raw = io.BytesIO()
    monkeypatch.setattr(sys, "stdout", io.TextIOWrapper(raw, encoding="cp1252"))
    monkeypatch.setattr(sys, "stderr", None)  # application Windows sans console
    configure_console()
    print("entrée.wav → sortie.wav ✔")
    sys.stdout.flush()
    assert "→ sortie.wav ✔" in raw.getvalue().decode("utf-8")
