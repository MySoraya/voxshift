"""Inventaire des périphériques audio et surveillance des branchements."""

from __future__ import annotations

import logging
import re
import subprocess
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass, field

from voxshift.audio.pactl import Pactl
from voxshift.core.exceptions import AudioBackendError, DeviceNotFoundError

log = logging.getLogger(__name__)

VOXSHIFT_PREFIX = "voxshift_"


@dataclass
class AudioDevice:
    name: str
    description: str
    kind: str  # "input" | "output"
    index: int
    sample_spec: str = ""
    state: str = ""
    is_monitor: bool = False
    is_voxshift: bool = False
    is_default: bool = False
    api: str = ""
    bus: str = ""
    active_port: str = ""
    properties: dict[str, str] = field(default_factory=dict)

    @property
    def label(self) -> str:
        tag = " (défaut)" if self.is_default else ""
        return f"{self.description}{tag}"

    @property
    def is_bluetooth(self) -> bool:
        return self.api == "bluez5" or self.bus == "bluetooth"


@dataclass
class ServerInfo:
    name: str
    version: str
    is_pipewire: bool
    default_source: str
    default_sink: str
    sample_spec: str


class DeviceManager:
    """Liste les micros et sorties via pactl (PipeWire ou PulseAudio)."""

    def __init__(self, pactl: Pactl | None = None):
        self.pactl = pactl or Pactl()

    def server_info(self) -> ServerInfo:
        info = self.pactl.server_info()
        name = info.get("Server Name", "")
        return ServerInfo(
            name=name,
            version=info.get("Server Version", ""),
            is_pipewire="PipeWire" in name,
            default_source=info.get("Default Source", ""),
            default_sink=info.get("Default Sink", ""),
            sample_spec=info.get("Default Sample Specification", ""),
        )

    def _build(self, raw: dict, kind: str, default: str) -> AudioDevice:
        props = raw.get("properties", {})
        monitor = kind == "input" and (
            raw.get("monitor_of_sink", "n/a") not in ("n/a", "", None) or props.get("device.class") == "monitor"
        )
        name = raw.get("name", "")
        return AudioDevice(
            name=name,
            description=raw.get("description") or props.get("device.description") or name,
            kind=kind,
            index=int(raw.get("index", -1)),
            sample_spec=raw.get("sample_specification", ""),
            state=raw.get("state", ""),
            is_monitor=monitor,
            is_voxshift=name.startswith(VOXSHIFT_PREFIX),
            is_default=(name == default),
            api=props.get("device.api", ""),
            bus=props.get("device.bus", ""),
            active_port=raw.get("active_port", ""),
            properties=props,
        )

    def inputs(self, include_monitors: bool = False, include_voxshift: bool = False) -> list[AudioDevice]:
        default = self._safe(self.pactl.default_source, "")
        devs = [self._build(r, "input", default) for r in self.pactl.sources()]
        return [d for d in devs if (include_monitors or not d.is_monitor) and (include_voxshift or not d.is_voxshift)]

    def outputs(self, include_voxshift: bool = False) -> list[AudioDevice]:
        default = self._safe(self.pactl.default_sink, "")
        devs = [self._build(r, "output", default) for r in self.pactl.sinks()]
        return [d for d in devs if include_voxshift or not d.is_voxshift]

    def find(self, name: str, kind: str) -> AudioDevice:
        pool = (
            self.inputs(include_monitors=True, include_voxshift=True)
            if kind == "input"
            else self.outputs(include_voxshift=True)
        )
        for d in pool:
            if d.name == name:
                return d
        raise DeviceNotFoundError(
            f"Périphérique introuvable : {name}",
            hint="Il a peut-être été débranché. Choisissez-en un autre dans Paramètres.",
        )

    def resolve_input(self, preferred: str | None) -> AudioDevice:
        """Micro physique à utiliser : préféré s'il existe, sinon défaut système (hors VoxShift)."""
        ins = self.inputs()
        if preferred:
            for d in ins:
                if d.name == preferred:
                    return d
            log.warning("Micro configuré absent (%s) : repli sur le micro par défaut", preferred)
        for d in ins:
            if d.is_default:
                return d
        if ins:
            return ins[0]
        raise DeviceNotFoundError(
            "Aucun microphone détecté.", hint="Branchez un micro ou vérifiez Paramètres > Son de GNOME."
        )

    def resolve_output(self, preferred: str | None) -> AudioDevice:
        outs = self.outputs()
        if preferred:
            for d in outs:
                if d.name == preferred:
                    return d
        for d in outs:
            if d.is_default:
                return d
        if outs:
            return outs[0]
        raise DeviceNotFoundError("Aucune sortie audio détectée.")

    @staticmethod
    def _safe(fn, default):
        try:
            return fn()
        except AudioBackendError:
            return default


_EVENT = re.compile(r"Event '(\w+)' on (source|sink|server|card) #?(\d*)")


class DeviceWatcher:
    """Surveille ``pactl subscribe`` et signale les ajouts/retraits (anti-rebond 300 ms)."""

    def __init__(self, pactl: Pactl, on_change: Callable[[list[tuple[str, str, int]]], None], debounce_s: float = 0.3):
        self.pactl = pactl
        self.on_change = on_change
        self.debounce_s = debounce_s
        self._proc: subprocess.Popen | None = None
        self._thread: threading.Thread | None = None
        self._stop = threading.Event()
        self._pending: list[tuple[str, str, int]] = []
        self._lock = threading.Lock()
        self._timer: threading.Timer | None = None

    def start(self) -> None:
        if self._thread or not self.pactl.available:
            return
        self._stop.clear()
        self._thread = threading.Thread(target=self._run, name="device-watch", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()
        if self._proc and self._proc.poll() is None:
            self._proc.terminate()
            try:
                self._proc.wait(timeout=2)
            except subprocess.TimeoutExpired:
                self._proc.kill()
        if self._timer:
            self._timer.cancel()
        self._thread = None

    def _run(self) -> None:
        while not self._stop.is_set():
            try:
                self._proc = self.pactl.subscribe()
                assert self._proc.stdout
                for line in self._proc.stdout:
                    if self._stop.is_set():
                        break
                    m = _EVENT.search(line)
                    if not m:
                        continue
                    action, facility, idx = m.group(1), m.group(2), int(m.group(3) or -1)
                    if (facility in ("source", "sink", "card") and action in ("new", "remove")) or (
                        facility == "server" and action == "change"
                    ):
                        self._queue((action, facility, idx))
            except Exception:
                log.exception("Surveillance des périphériques interrompue")
            if not self._stop.is_set():
                time.sleep(2.0)  # serveur audio redémarré : on se réabonne

    def _queue(self, ev: tuple[str, str, int]) -> None:
        with self._lock:
            self._pending.append(ev)
            if self._timer:
                self._timer.cancel()
            self._timer = threading.Timer(self.debounce_s, self._flush)
            self._timer.daemon = True
            self._timer.start()

    def _flush(self) -> None:
        with self._lock:
            events, self._pending = self._pending, []
        if events:
            try:
                self.on_change(events)
            except Exception:
                log.exception("Erreur dans le traitement d'un changement de périphérique")
