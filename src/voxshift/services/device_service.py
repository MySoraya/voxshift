"""Service périphériques : inventaire, branchement à chaud, micro virtuel, fabriques de flux.

Indépendant du système : tout ce qui est propre à Linux ou Windows est dans
:mod:`voxshift.audio.platforms`.
"""

from __future__ import annotations

import logging
from collections.abc import Callable

from voxshift.app.config import VoxShiftConfig
from voxshift.audio.devices import AudioDevice, ServerInfo
from voxshift.audio.platforms import AudioPlatform, WindowsPlatform, create_platform
from voxshift.audio.virtual_microphone import VirtualMicStatus
from voxshift.core.events import EventBus, EventType
from voxshift.core.exceptions import AudioBackendError
from voxshift.core.paths import Paths

log = logging.getLogger(__name__)


class DeviceService:
    def __init__(
        self,
        paths: Paths,
        bus: EventBus,
        config_provider: Callable[[], VoxShiftConfig],
        pactl=None,
        platform: AudioPlatform | None = None,
    ):
        self.bus = bus
        self.config_provider = config_provider
        cfg = config_provider()
        self.platform: AudioPlatform = platform or create_platform(
            paths.run_dir / "vmic_state.json", cfg.virtual_mic, cfg.audio.sample_rate, pactl
        )
        self.watcher = self.platform.make_watcher(self._on_devices_changed)
        self._known: set[str] = set()

    # ------------------------------------------------------------ accesseurs
    @property
    def devices(self):
        return self.platform.devices

    @property
    def vmic(self):
        return self.platform.vmic

    @property
    def windows(self) -> bool:
        return isinstance(self.platform, WindowsPlatform)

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
    def _all_names(self) -> set[str]:
        ins = {d.name for d in self.devices.inputs(include_monitors=True, include_voxshift=True)}
        return ins | {d.name for d in self.devices.outputs(include_voxshift=True)}

    def start_watching(self) -> None:
        try:
            self._known = self._all_names()
        except AudioBackendError:
            self._known = set()
        self.watcher.start()

    def stop_watching(self) -> None:
        self.watcher.stop()

    def _on_devices_changed(self, events) -> None:
        try:
            now = self._all_names()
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

    def create_vmic(self, make_default: bool | None = None) -> VirtualMicStatus:
        if make_default is None:
            make_default = self.config_provider().virtual_mic.set_as_default
        st = self.vmic.create(make_default=make_default)
        self.bus.publish(EventType.VMIC_CHANGED, exists=st.exists, is_default=st.is_default)
        return st

    def remove_vmic(self) -> None:
        self.vmic.remove()
        self.bus.publish(EventType.VMIC_CHANGED, exists=False)

    def verify_vmic(self) -> tuple[bool, str]:
        return self.vmic.verify_signal_path()

    def enforce_capture_routing(self) -> bool:
        """Garde anti-boucle : remet la capture sur le micro physique si le système l'a déplacée."""
        try:
            return self.platform.enforce_capture_routing(self.current_input())
        except AudioBackendError:
            return False

    # ------------------------------------------------------- fabriques de flux
    def capture_factory(self, device_name: str | None = None):
        cfg = self.config_provider()
        sr = cfg.audio.sample_rate
        frag = sr * cfg.audio.fragment_ms // 1000

        def factory():
            # Résolution à chaque (re)connexion : si le micro choisi a disparu, repli sur le micro
            # par défaut, jamais sur le micro virtuel de VoxShift (boucle).
            name = device_name or self.current_input().name
            if self.platform.is_virtual_device(name):
                raise AudioBackendError("Le micro VoxShift ne peut pas être sa propre source (boucle).")
            return self.platform.open_capture(name, sr, frag)

        return factory

    def vmic_sink_factory(self):
        sr = self.config_provider().audio.sample_rate
        return lambda: self.platform.open_vmic_playback(sr, 30)

    def monitor_sink_factory(self, device_name: str | None = None):
        sr = self.config_provider().audio.sample_rate

        def factory():
            return self.platform.open_playback(device_name or self.current_monitor_output().name, sr, 60)

        return factory
