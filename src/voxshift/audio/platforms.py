"""Plateformes audio : une interface, une implémentation par système.

* :class:`LinuxPulsePlatform` — PipeWire ou PulseAudio (libpulse-simple + pactl), micro virtuel créé à la volée.
* :class:`WindowsPlatform` — WASAPI via sounddevice, micro virtuel fourni par le pilote VB-CABLE.

Le reste de l'application ne dépend que de :class:`AudioPlatform`.
"""

from __future__ import annotations

import logging
import sys
from collections.abc import Callable
from pathlib import Path
from typing import Protocol

from voxshift.audio.capture import CaptureSource
from voxshift.audio.devices import AudioDevice, ServerInfo
from voxshift.audio.playback import PlaybackSink
from voxshift.audio.virtual_microphone import VirtualMicStatus
from voxshift.core.exceptions import AudioBackendError

log = logging.getLogger(__name__)

IS_WINDOWS = sys.platform == "win32"
CAPTURE_STREAM_NAME = "VoxShift — micro"

DeviceChangeCallback = Callable[[list[tuple[str, str, int]]], None]


class DeviceInventory(Protocol):
    def server_info(self) -> ServerInfo: ...
    def inputs(self, include_monitors: bool = False, include_voxshift: bool = False) -> list[AudioDevice]: ...
    def outputs(self, include_voxshift: bool = False) -> list[AudioDevice]: ...
    def resolve_input(self, preferred: str | None) -> AudioDevice: ...
    def resolve_output(self, preferred: str | None) -> AudioDevice: ...


class VirtualMic(Protocol):
    description: str

    def status(self) -> VirtualMicStatus: ...
    def create(self, make_default: bool = False) -> VirtualMicStatus: ...
    def remove(self) -> None: ...
    def unset_default(self) -> None: ...
    def verify_signal_path(self, duration_s: float = 0.6, freq: float = 440.0) -> tuple[bool, str]: ...


class Watcher(Protocol):
    def start(self) -> None: ...
    def stop(self) -> None: ...


class AudioPlatform(Protocol):
    name: str
    devices: DeviceInventory
    vmic: VirtualMic

    def make_watcher(self, on_change: DeviceChangeCallback) -> Watcher: ...
    def is_virtual_device(self, name: str) -> bool: ...
    def open_capture(self, device_name: str, sample_rate: int, fragment: int) -> CaptureSource: ...
    def open_playback(self, device_name: str, sample_rate: int, buffer_ms: int) -> PlaybackSink: ...
    def open_vmic_playback(self, sample_rate: int, buffer_ms: int) -> PlaybackSink: ...
    def enforce_capture_routing(self, target: AudioDevice) -> bool: ...


# ----------------------------------------------------------------------- Linux
class LinuxPulsePlatform:
    name = "linux-pulse"

    def __init__(
        self,
        state_file: Path,
        pactl=None,
        sink_name: str = "voxshift_sink",
        source_name: str = "voxshift_mic",
        description: str = "VoxShift Microphone",
        sample_rate: int = 48000,
        channels: int = 1,
    ):
        from voxshift.audio.devices import DeviceManager
        from voxshift.audio.pactl import Pactl
        from voxshift.audio.virtual_microphone import VirtualMicrophone

        self.pactl = pactl or Pactl()
        self.devices = DeviceManager(self.pactl)
        self.vmic = VirtualMicrophone(
            state_file, self.pactl, sink_name, source_name, description, sample_rate, channels
        )

    def make_watcher(self, on_change: DeviceChangeCallback) -> Watcher:
        from voxshift.audio.devices import DeviceWatcher

        return DeviceWatcher(self.pactl, on_change)

    def is_virtual_device(self, name: str) -> bool:
        return name.startswith("voxshift_")

    def open_capture(self, device_name: str, sample_rate: int, fragment: int) -> CaptureSource:
        from voxshift.audio.pulse_simple import PulseCapture

        return PulseCapture(device_name, sample_rate, 1, fragment, stream_name=CAPTURE_STREAM_NAME)

    def open_playback(self, device_name: str, sample_rate: int, buffer_ms: int) -> PlaybackSink:
        from voxshift.audio.pulse_simple import PulsePlayback

        return PulsePlayback(device_name, sample_rate, 1, buffer_ms, stream_name="VoxShift — écoute de contrôle")

    def open_vmic_playback(self, sample_rate: int, buffer_ms: int) -> PlaybackSink:
        from voxshift.audio.pulse_simple import PulsePlayback

        return PulsePlayback(self.vmic.sink_name, sample_rate, 1, buffer_ms, stream_name="VoxShift — voix transformée")

    def enforce_capture_routing(self, target: AudioDevice) -> bool:
        """Remet la capture de VoxShift sur le micro physique si le gestionnaire de session l'a déplacée.

        Constaté sur PipeWire 1.0.5 / WirePlumber : quand « VoxShift Microphone » devient le micro par
        défaut, la capture de VoxShift est déplacée vers lui (boucle, plus aucune voix).
        """
        try:
            sources = {int(s["index"]): s.get("name", "") for s in self.pactl.sources()}
            fixed = False
            for so in self.pactl.source_outputs():
                if so.get("properties", {}).get("media.name") != CAPTURE_STREAM_NAME:
                    continue
                current = sources.get(int(so.get("source", -1) or -1), "")
                if current and current != target.name:
                    self.pactl.move_source_output(int(so["index"]), target.name)
                    log.warning("Capture déplacée par le système vers %s : remise sur %s", current, target.name)
                    fixed = True
            return fixed
        except (AudioBackendError, ValueError, KeyError) as exc:
            log.debug("Vérification du routage impossible : %s", exc)
            return False


# --------------------------------------------------------------------- Windows
class WindowsPlatform:
    name = "windows-wasapi"

    def __init__(self, description: str = "VoxShift Microphone"):
        from voxshift.audio.windows_backend import WindowsDeviceManager, WindowsVirtualCable

        self.devices = WindowsDeviceManager()
        self.vmic = WindowsVirtualCable(self.devices, description)

    def make_watcher(self, on_change: DeviceChangeCallback) -> Watcher:
        from voxshift.audio.windows_backend import PollingDeviceWatcher

        return PollingDeviceWatcher(self.devices, on_change)

    def is_virtual_device(self, name: str) -> bool:
        return "CABLE" in name.upper()

    def open_capture(self, device_name: str, sample_rate: int, fragment: int) -> CaptureSource:
        from voxshift.audio.windows_backend import SoundDeviceCapture

        return SoundDeviceCapture(self.devices.index_of(device_name, "input"), sample_rate, 1, fragment)

    def open_playback(self, device_name: str, sample_rate: int, buffer_ms: int) -> PlaybackSink:
        from voxshift.audio.windows_backend import SoundDevicePlayback

        return SoundDevicePlayback(self.devices.index_of(device_name, "output"), sample_rate, 1, buffer_ms)

    def open_vmic_playback(self, sample_rate: int, buffer_ms: int) -> PlaybackSink:
        from voxshift.audio.windows_backend import SoundDevicePlayback

        return SoundDevicePlayback(self.vmic.playback_device().index, sample_rate, 1, buffer_ms)

    def enforce_capture_routing(self, target: AudioDevice) -> bool:
        return False  # WASAPI ne déplace pas les flux ouverts sur un périphérique explicite


def create_platform(state_file: Path, virtual_mic_config, sample_rate: int, pactl=None) -> AudioPlatform:
    """Plateforme du système courant (Linux par défaut ; ``pactl`` explicite = Linux, utile aux tests)."""
    if IS_WINDOWS and pactl is None:
        return WindowsPlatform(virtual_mic_config.description)
    vm = virtual_mic_config
    return LinuxPulsePlatform(state_file, pactl, vm.sink_name, vm.source_name, vm.description, sample_rate, vm.channels)
