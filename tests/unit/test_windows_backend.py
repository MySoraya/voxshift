"""Portage Windows simulé : inventaire WASAPI, détection VB-CABLE, flux, choix du backend."""

import sys
import types

import numpy as np
import pytest


class _FakeStream:
    def __init__(self, **kw):
        self.kw = kw
        self.latency = 0.012
        self.written = []

    def start(self):
        pass

    def stop(self):
        pass

    def close(self):
        pass

    def read(self, n):
        return np.full((n, self.kw["channels"]), 0.1, dtype=np.float32), False

    def write(self, data):
        self.written.append(data)


def _fake_sd(with_cable=True):
    sd = types.ModuleType("sounddevice")
    devs = [
        {"name": "Microphone (Realtek)", "max_input_channels": 2, "max_output_channels": 0, "hostapi": 1},
        {"name": "Haut-parleurs (Realtek)", "max_input_channels": 0, "max_output_channels": 2, "hostapi": 1},
        {"name": "Microphone (Realtek) MME", "max_input_channels": 2, "max_output_channels": 0, "hostapi": 0},
    ]
    if with_cable:
        devs += [
            {
                "name": "CABLE Input (VB-Audio Virtual Cable)",
                "max_input_channels": 0,
                "max_output_channels": 2,
                "hostapi": 1,
            },
            {
                "name": "CABLE Output (VB-Audio Virtual Cable)",
                "max_input_channels": 2,
                "max_output_channels": 0,
                "hostapi": 1,
            },
        ]
    apis = [
        {"name": "MME", "default_input_device": 2, "default_output_device": -1},
        {"name": "Windows WASAPI", "default_input_device": 0, "default_output_device": 1},
    ]
    sd.query_devices = lambda device=None, kind=None: devs if device is None else devs[device]
    sd.query_hostapis = lambda index=None: apis if index is None else apis[index]
    sd.WasapiSettings = lambda auto_convert=False: {"auto_convert": auto_convert}
    sd.InputStream = lambda **kw: _FakeStream(**kw)
    sd.OutputStream = lambda **kw: _FakeStream(**kw)
    sd._terminate = sd._initialize = lambda: None
    return sd


@pytest.fixture
def win(monkeypatch):
    def install(with_cable=True):
        monkeypatch.setitem(sys.modules, "sounddevice", _fake_sd(with_cable))
        from voxshift.audio import windows_backend as wb

        return wb

    return install


def test_wasapi_inventory_and_cable_hidden(win):
    wb = win()
    dm = wb.WindowsDeviceManager()
    assert [d.name for d in dm.inputs()] == ["Microphone (Realtek)"]  # WASAPI seulement, câble masqué
    assert dm.resolve_input(None).is_default
    assert "WASAPI" in dm.server_info().name


def test_vb_cable_detected_or_clear_error(win):
    from voxshift.core.exceptions import VirtualMicrophoneError

    wb = win(True)
    st = wb.WindowsVirtualCable(wb.WindowsDeviceManager()).create(make_default=True)
    assert st.exists and "CABLE Output" in st.detail
    wb = win(False)
    with pytest.raises(VirtualMicrophoneError) as e:
        wb.WindowsVirtualCable(wb.WindowsDeviceManager()).create()
    assert "vb-audio.com" in e.value.hint


def test_streams_mono_float32_and_wasapi_conversion(win):
    wb = win()
    cap = wb.SoundDeviceCapture(0, 48000, 1, 480)
    x = cap.read(480)
    assert x.shape == (480,) and x.dtype == np.float32
    assert cap.stream.kw["extra_settings"] == {"auto_convert": True}  # 48 kHz quel que soit le format du périphérique
    pb = wb.SoundDevicePlayback(3, 48000, 1, 30)
    pb.write(np.zeros(480, dtype=np.float32))
    assert pb.stream.written[0].shape == (480, 1)


def test_device_service_uses_windows_backend(win, home, monkeypatch):
    win()
    from voxshift.app.config import VoxShiftConfig
    from voxshift.audio import platforms
    from voxshift.core.events import EventBus
    from voxshift.core.paths import get_paths
    from voxshift.services import device_service

    monkeypatch.setattr(platforms, "IS_WINDOWS", True)
    ds = device_service.DeviceService(get_paths(), EventBus(), lambda: VoxShiftConfig())
    assert ds.windows and ds.vmic_status().exists
    cap = ds.capture_factory()()
    assert cap.read(480).shape == (480,)
    out = ds.vmic_sink_factory()()
    assert out.stream.kw["device"] == 3  # « CABLE Input »
    assert ds.enforce_capture_routing() is False
