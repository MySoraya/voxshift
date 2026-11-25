"""Service périphériques : inventaire, branchement à chaud, micro virtuel, fabriques de flux."""

from __future__ import annotations

import logging
import sys
from collections.abc import Callable

from voxshift.app.config import VoxShiftConfig
from voxshift.audio.devices import AudioDevice, DeviceManager, DeviceWatcher, ServerInfo
from voxshift.audio.pactl import Pactl
from voxshift.audio.pulse_simple import PulseCapture, PulsePlayback
from voxshift.audio.virtual_microphone import VirtualMicrophone, VirtualMicStatus
from voxshift.core.events import EventBus, EventType
from voxshift.core.exceptions import AudioBackendError
from voxshift.core.paths import Paths

log = logging.getLogger(__name__)

IS_WINDOWS = sys.platform == "win32"


class DeviceService:
    def __init__(
        self, paths: Paths, bus: EventBus, config_provider: Callable[[], VoxShiftConfig], pactl: Pactl | None = None
    ):
        self.bus = bus
        self.config_provider = config_provider
        cfg = config_provider()
        vm = cfg.virtual_mic
        self.windows = IS_WINDOWS and pactl is None
        if self.windows:
            from voxshift.audio.windows_backend import PollingDeviceWatcher, WindowsDeviceManager, WindowsVirtualCable

            self.pactl = None
            self.devices = WindowsDeviceManager()
            self.vmic = WindowsVirtualCable(self.devices, vm.description)
            self.watcher = PollingDeviceWatcher(self.devices, self._on_devices_changed)
            self._known: set[str] = set()
            return
        self.pactl = pactl or Pactl()
        self.devices = DeviceManager(self.pactl)
        self.vmic = VirtualMicrophone(
            paths.run_dir / "vmic_state.json",
            self.pactl,
            vm.sink_name,
            vm.source_name,
            vm.description,
            cfg.audio.sample_rate,
            vm.channels,
        )
        self.watcher = DeviceWatcher(self.pactl, self._on_devices_changed)
        self._known: set[str] = set()

    # ----------------------------------------------------------- inventaire
    def server(self) -> ServerInfo | None:
        try:
            return self.devices.server_info()
        except AudioBackendError:
            return None

    def inputs(self) -> list[AudioDevice]:
        return self.devices.inputs()

    def outputs(self) -> list[AudioDevice]:
        return self.devices.outputs()

    def current_input(self) -> AudioDevice:
        return self.devices.resolve_input(self.config_provider().audio.input_device)

    def current_monitor_output(self) -> AudioDevice:
        return self.devices.resolve_output(self.config_provider().audio.monitor_device)

    # ----------------------------------------------------------- surveillance
    def start_watching(self) -> None:
        if self.windows:
            self.watcher.start()
            return
        try:
            self._known = {d.name for d in self.devices.inputs(True, True)} | {
                d.name for d in self.devices.outputs(True)
            }
        except AudioBackendError:
            self._known = set()
        self.watcher.start()

    def stop_watching(self) -> None:
        self.watcher.stop()

    def _on_devices_changed(self, events) -> None:
        try:
            now = {d.name for d in self.devices.inputs(True, True)} | {d.name for d in self.devices.outputs(True)}
        except AudioBackendError:
            return
        added, removed = sorted(now - self._known), sorted(self._known - now)
        self._known = now
        if added or removed:
            log.info("Périphériques modifiés : +%s −%s", added, removed)
        self.bus.publish(EventType.DEVICES_CHANGED, added=added, removed=removed)
        vm = self.config_provider().virtual_mic
        if vm.source_name in removed or vm.sink_name in removed:
            self.bus.publish(EventType.VMIC_CHANGED, exists=False, reason="supprimé par le serveur audio")

    # ----------------------------------------------------------- micro virtuel
    def vmic_status(self) -> VirtualMicStatus | None:
        try:
            return self.vmic.status()
        except AudioBackendError:
            return None

    def create_vmic(self) -> VirtualMicStatus:
        st = self.vmic.create(make_default=self.config_provider().virtual_mic.set_as_default)
        self.bus.publish(EventType.VMIC_CHANGED, exists=st.exists, is_default=st.is_default)
        return st

    def remove_vmic(self) -> None:
        self.vmic.remove()
        self.bus.publish(EventType.VMIC_CHANGED, exists=False)

    def verify_vmic(self) -> tuple[bool, str]:
        return self.vmic.verify_signal_path()

    # ------------------------------------------------------ garde anti-boucle
    CAPTURE_STREAM_NAME = "VoxShift — micro"

    def enforce_capture_routing(self) -> bool:
        """Remet le flux de capture de VoxShift sur le micro physique s'il a été déplacé.

        Constaté sur PipeWire 1.0.5 / WirePlumber : quand « VoxShift Microphone » devient le micro par
        défaut, le gestionnaire de session déplace aussi la capture de VoxShift vers lui — VoxShift
        s'écouterait alors lui-même (boucle, plus aucune voix). Renvoie True si une correction a eu lieu.
        """
        if self.windows:
            return False
        try:
            target = self.current_input()
            sources = {int(s["index"]): s.get("name", "") for s in self.pactl.sources()}
            fixed = False
            for so in self.pactl.source_outputs():
                props = so.get("properties", {})
                if props.get("media.name") != self.CAPTURE_STREAM_NAME:
                    continue
                cur = sources.get(int(so.get("source", -1) or -1), "")
                if cur and cur != target.name:
                    self.pactl.move_source_output(int(so["index"]), target.name)
                    log.warning("Capture VoxShift déplacée par le système vers %s : remise sur %s", cur, target.name)
                    fixed = True
            return fixed
        except (AudioBackendError, ValueError, KeyError) as exc:
            log.debug("Vérification du routage impossible : %s", exc)
            return False

    def _win_capture(self, name, sr, frag):
        from voxshift.audio.windows_backend import SoundDeviceCapture

        return SoundDeviceCapture(self.devices.index_of(name, "input"), sr, 1, frag)

    def _win_playback(self, index, sr, buffer_ms):
        from voxshift.audio.windows_backend import SoundDevicePlayback

        return SoundDevicePlayback(index, sr, 1, buffer_ms)

    # ------------------------------------------------------- fabriques de flux
    def capture_factory(self, device_name: str | None = None):
        cfg = self.config_provider()
        sr = cfg.audio.sample_rate
        frag = sr * cfg.audio.fragment_ms // 1000

        def factory():
            # Résolution à chaque (re)connexion : si le micro choisi a disparu,
            # on bascule sur le micro par défaut (jamais sur le micro VoxShift).
            name = device_name or self.devices.resolve_input(self.config_provider().audio.input_device).name
            if name.startswith("voxshift_") or (self.windows and "CABLE" in name.upper()):
                raise AudioBackendError("Le micro VoxShift ne peut pas être sa propre source (boucle).")
            if self.windows:
                return self._win_capture(name, sr, frag)
            return PulseCapture(name, sr, 1, frag, stream_name=self.CAPTURE_STREAM_NAME)

        return factory

    def vmic_sink_factory(self):
        cfg = self.config_provider()
        sr = cfg.audio.sample_rate
        name = cfg.virtual_mic.sink_name

        def factory():
            if self.windows:
                return self._win_playback(self.vmic.playback_device().index, sr, 30)
            return PulsePlayback(
                name,
                sr,
                cfg.virtual_mic.channels if cfg.virtual_mic.channels == 1 else 1,
                30,
                stream_name="VoxShift — voix transformée",
            )

        return factory

    def monitor_sink_factory(self, device_name: str | None = None):
        cfg = self.config_provider()
        sr = cfg.audio.sample_rate

        def factory():
            name = device_name or self.devices.resolve_output(self.config_provider().audio.monitor_device).name
            if self.windows:
                return self._win_playback(self.devices.index_of(name, "output"), sr, 60)
            return PulsePlayback(name, sr, 1, 60, stream_name="VoxShift — écoute de contrôle")

        return factory
