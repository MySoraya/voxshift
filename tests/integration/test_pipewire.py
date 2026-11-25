"""Intégration avec le vrai serveur audio (PipeWire/PulseAudio).

Crée un micro virtuel TEMPORAIRE puis le supprime et restaure la configuration.
Ne s'exécute qu'avec l'accord explicite : VOXSHIFT_TEST_PIPEWIRE=1.
"""

import numpy as np
import pytest

from conftest import SR, harmonic_voice

pytestmark = pytest.mark.pipewire


@pytest.fixture
def vmic(tmp_path):
    from voxshift.audio.pactl import Pactl
    from voxshift.audio.virtual_microphone import VirtualMicrophone

    pa = Pactl()
    before = (pa.default_source(), pa.default_sink())
    vm = VirtualMicrophone(
        tmp_path / "vmic.json",
        pa,
        sink_name="voxshift_test_sink",
        source_name="voxshift_test_mic",
        description="VoxShift Test Microphone",
    )
    yield vm
    vm.remove()
    assert (pa.default_source(), pa.default_sink()) == before  # configuration restaurée
    assert not [m for m in pa.modules() if "voxshift_test" in (m.get("argument") or "")]


def test_virtual_mic_is_a_real_source_and_transmits(vmic):
    from voxshift.audio.devices import DeviceManager

    st = vmic.create()
    assert st.exists
    names = {d.name: d for d in DeviceManager(vmic.pactl).inputs(include_voxshift=True)}
    assert "voxshift_test_mic" in names and not names["voxshift_test_mic"].is_monitor  # visible par Chrome
    ok, msg = vmic.verify_signal_path()
    assert ok, msg


def test_transformed_voice_reaches_virtual_mic(vmic):
    """Test complet : pipeline (DSP +12 demi-tons) → micro virtuel → relecture → hauteur doublée."""
    import threading
    import time

    from voxshift.audio.audio_pipeline import AudioPipeline, PipelineOptions
    from voxshift.audio.capture import ArraySource
    from voxshift.audio.pulse_simple import PulseCapture, PulsePlayback
    from voxshift.core.events import EventBus
    from voxshift.voice_engine.converter import EngineSpec, VoiceConverter
    from voxshift.voice_engine.dsp_utils import median_f0, resample, yin_f0
    from voxshift.voice_engine.registry import build_default_registry

    vmic.create()
    bus = EventBus()
    conv = VoiceConverter(build_default_registry(), bus, SR)
    conv.load(EngineSpec("dsp", {"semitones": 12.0}, {}, "t", "t"), blocking=True)
    pipe = AudioPipeline(conv, bus, PipelineOptions(noise_gate_db=-100.0, highpass_hz=0.0))
    got, stop = [], threading.Event()

    def rec():
        with PulseCapture("voxshift_test_mic", SR, 1, 480) as cap:
            while not stop.is_set():
                got.append(cap.read(480))

    th = threading.Thread(target=rec, daemon=True)
    th.start()
    time.sleep(0.3)
    src = ArraySource(np.concatenate([harmonic_voice(140.0, 3.0), np.zeros(SR, dtype=np.float32)]), SR)
    pipe.start(lambda: src, lambda: PulsePlayback("voxshift_test_sink", SR, 1, 30), None)
    src.exhausted.wait(10)
    time.sleep(0.8)
    st = pipe.stats()
    pipe.stop()
    stop.set()
    th.join(2)
    y = np.concatenate(got)
    v = y[np.abs(y) > 1e-3]
    assert v.size > SR, "aucun signal reçu sur le micro virtuel"
    f0 = median_f0(yin_f0(resample(v, SR, 16000), 16000, 160))
    assert abs(f0 - 280.0) / 280.0 < 0.06, f0  # la voix TRANSFORMÉE (hauteur doublée) sort du micro virtuel
    assert st.underruns < 10
