"""Audio Windows : WASAPI via sounddevice (PortAudio inclus dans la roue Windows) + câble virtuel.

Windows n'offre pas d'API pour créer un micro virtuel depuis une application : il faut un pilote.
VoxShift utilise **VB-CABLE** (VB-Audio, gratuit) : VoxShift joue la voix transformée dans
« CABLE Input », et les applications (Chrome, WhatsApp Desktop…) choisissent « CABLE Output » comme micro.

Non testé sur un vrai Windows au moment de l'écriture (développé sous Linux) : voir docs/WINDOWS.md.
"""

from __future__ import annotations

import logging
import threading
import time
from dataclasses import dataclass

import numpy as np

from voxshift.audio.devices import AudioDevice, ServerInfo
from voxshift.audio.virtual_microphone import VirtualMicStatus
from voxshift.core.exceptions import (
    AudioBackendError,
    DeviceDisconnectedError,
    DeviceNotFoundError,
    VirtualMicrophoneError,
)

log = logging.getLogger(__name__)

VB_CABLE_URL = "https://vb-audio.com/Cable/"
CABLE_PLAYBACK_HINT = "CABLE Input"  # côté lecture : VoxShift y écrit
CABLE_RECORD_HINT = "CABLE Output"  # côté enregistrement : Chrome/WhatsApp le choisissent comme micro


def _sd():
    try:
        import sounddevice as sd
    except (ImportError, OSError) as exc:
        raise AudioBackendError("Le module sounddevice est absent.", hint="Relancez scripts\\install.ps1") from exc
    return sd


def _wasapi_index(sd) -> int | None:
    for i, api in enumerate(sd.query_hostapis()):
        if "WASAPI" in api["name"]:
            return i
    return None


@dataclass
class _Dev:
    index: int
    name: str
    max_in: int
    max_out: int
    hostapi: int


class WindowsDeviceManager:
    """Inventaire WASAPI (repli sur l'API hôte par défaut si WASAPI est indisponible)."""

    def _devices(self) -> tuple[list[_Dev], dict]:
        sd = _sd()
        api = _wasapi_index(sd)
        apis = sd.query_hostapis()
        api_info = apis[api] if api is not None else apis[0]
        devs = [
            _Dev(i, d["name"], d["max_input_channels"], d["max_output_channels"], d["hostapi"])
            for i, d in enumerate(sd.query_devices())
            if api is None or d["hostapi"] == api
        ]
        return devs, api_info

    def refresh(self) -> None:
        sd = _sd()
        try:  # PortAudio ne voit les nouveaux périphériques qu'après réinitialisation
            sd._terminate()
            sd._initialize()
        except Exception:  # pragma: no cover
            pass

    def server_info(self) -> ServerInfo:
        devs, api = self._devices()
        din = next((d.name for d in devs if d.index == api.get("default_input_device")), "")
        dout = next((d.name for d in devs if d.index == api.get("default_output_device")), "")
        return ServerInfo(
            name=f"Windows {api['name']}",
            version="",
            is_pipewire=False,
            default_source=din,
            default_sink=dout,
            sample_spec="",
        )

    def _build(self, d: _Dev, kind: str, default_index: int) -> AudioDevice:
        is_cable = "CABLE" in d.name.upper() or "VB-AUDIO" in d.name.upper()
        return AudioDevice(
            name=d.name,
            description=d.name,
            kind=kind,
            index=d.index,
            is_voxshift=is_cable,
            is_default=(d.index == default_index),
            api="wasapi",
        )

    def inputs(self, include_monitors: bool = False, include_voxshift: bool = False) -> list[AudioDevice]:
        devs, api = self._devices()
        out = [self._build(d, "input", api.get("default_input_device", -1)) for d in devs if d.max_in > 0]
        return [d for d in out if include_voxshift or not d.is_voxshift]

    def outputs(self, include_voxshift: bool = False) -> list[AudioDevice]:
        devs, api = self._devices()
        out = [self._build(d, "output", api.get("default_output_device", -1)) for d in devs if d.max_out > 0]
        return [d for d in out if include_voxshift or not d.is_voxshift]

    def _resolve(self, items: list[AudioDevice], preferred: str | None, what: str) -> AudioDevice:
        if preferred:
            for d in items:
                if d.name == preferred:
                    return d
        for d in items:
            if d.is_default:
                return d
        if items:
            return items[0]
        raise DeviceNotFoundError(f"Aucun {what} détecté.")

    def resolve_input(self, preferred: str | None) -> AudioDevice:
        return self._resolve(self.inputs(), preferred, "microphone")

    def resolve_output(self, preferred: str | None) -> AudioDevice:
        return self._resolve(self.outputs(), preferred, "sortie audio")

    def find(self, name: str, kind: str) -> AudioDevice:
        pool = self.inputs(include_voxshift=True) if kind == "input" else self.outputs(include_voxshift=True)
        for d in pool:
            if d.name == name:
                return d
        raise DeviceNotFoundError(f"Périphérique introuvable : {name}")

    def index_of(self, name: str, kind: str) -> int:
        return self.find(name, kind).index


class WindowsVirtualCable:
    """Même interface que VirtualMicrophone (Linux), adossée au pilote VB-CABLE."""

    def __init__(self, devices: WindowsDeviceManager, description: str = "VoxShift Microphone"):
        self.devices = devices
        self.description = description

    def _cable(self) -> tuple[AudioDevice | None, AudioDevice | None]:
        play = next(
            (d for d in self.devices.outputs(include_voxshift=True) if CABLE_PLAYBACK_HINT.upper() in d.name.upper()),
            None,
        )
        rec = next(
            (d for d in self.devices.inputs(include_voxshift=True) if CABLE_RECORD_HINT.upper() in d.name.upper()), None
        )
        return play, rec

    def status(self) -> VirtualMicStatus:
        play, rec = self._cable()
        return VirtualMicStatus(
            exists=bool(play and rec),
            sink_exists=bool(play),
            source_exists=bool(rec),
            is_default=False,
            source_state="VB-CABLE" if rec else "",
            owned=False,
            detail=f"micro à choisir dans l'application : « {rec.name} »" if rec else "",
        )

    def create(self, make_default: bool = False) -> VirtualMicStatus:
        st = self.status()
        if not st.exists:
            raise VirtualMicrophoneError(
                "Le câble audio virtuel VB-CABLE n'est pas installé.",
                hint=f"Installez-le une fois (gratuit, droits administrateur) : {VB_CABLE_URL} puis redémarrez Windows.",
            )
        if make_default:
            log.info("Windows : choisissez « CABLE Output » comme micro dans Chrome/WhatsApp (défaut système inchangé)")
        return st

    def playback_device(self) -> AudioDevice:
        play, _ = self._cable()
        if play is None:
            raise VirtualMicrophoneError("VB-CABLE absent.", hint=VB_CABLE_URL)
        return play

    def remove(self) -> None:
        """Rien à supprimer : le pilote reste installé, VoxShift arrête simplement d'y écrire."""

    def unset_default(self) -> None:
        pass

    def verify_signal_path(self, duration_s: float = 0.6, freq: float = 440.0) -> tuple[bool, str]:
        play, rec = self._cable()
        if not (play and rec):
            return False, "VB-CABLE absent"
        sr = 48000
        t = np.arange(int(sr * duration_s)) / sr
        tone = (0.25 * np.sin(2 * np.pi * freq * t)).astype(np.float32)
        got: list[np.ndarray] = []
        stop = threading.Event()

        def rec_loop():
            try:
                with SoundDeviceCapture(rec.index, sr, 1, 480) as cap:
                    while not stop.is_set():
                        got.append(cap.read(480))
            except Exception as exc:  # pragma: no cover
                log.warning("Lecture VB-CABLE : %s", exc)

        th = threading.Thread(target=rec_loop, daemon=True)
        th.start()
        time.sleep(0.3)
        with SoundDevicePlayback(play.index, sr, 1, 40) as pb:
            for i in range(0, len(tone), 480):
                pb.write(tone[i : i + 480])
        time.sleep(0.3)
        stop.set()
        th.join(2)
        sig = np.concatenate(got) if got else np.zeros(0, dtype=np.float32)
        level = float(np.sqrt(np.mean(sig**2))) if sig.size else 0.0
        return (level > 0.02), f"niveau reçu {20 * np.log10(max(level, 1e-9)):.1f} dBFS"


class _SDStream:
    def __init__(self):
        self._closed = False

    def latency_s(self) -> float:
        try:
            lat = self.stream.latency
            return float(lat if not isinstance(lat, (tuple, list)) else lat[0])
        except Exception:
            return 0.0

    def close(self) -> None:
        if not self._closed:
            self._closed = True
            try:
                self.stream.stop()
                self.stream.close()
            except Exception:  # pragma: no cover
                pass

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.close()


def _extra(sd, device) -> object | None:
    """WASAPI partagé : conversion de fréquence automatique (le pipeline travaille à 48 kHz)."""
    try:
        api = sd.query_hostapis(sd.query_devices(device)["hostapi"])["name"]
        if "WASAPI" in api:
            return sd.WasapiSettings(auto_convert=True)
    except Exception:
        pass
    return None


class SoundDeviceCapture(_SDStream):
    def __init__(self, device, rate: int = 48000, channels: int = 1, fragment_frames: int = 480):
        super().__init__()
        sd = _sd()
        try:
            self.stream = sd.InputStream(
                device=device,
                samplerate=rate,
                channels=channels,
                dtype="float32",
                blocksize=fragment_frames,
                latency="low",
                extra_settings=_extra(sd, device),
            )
            self.stream.start()
        except Exception as exc:
            raise AudioBackendError(f"Ouverture du micro impossible : {exc}") from exc

    def read(self, frames: int) -> np.ndarray:
        try:
            data, _overflow = self.stream.read(frames)
        except Exception as exc:
            raise DeviceDisconnectedError(f"Lecture audio interrompue : {exc}") from exc
        return np.ascontiguousarray(data[:, 0] if data.ndim == 2 else data, dtype=np.float32)


class SoundDevicePlayback(_SDStream):
    def __init__(self, device, rate: int = 48000, channels: int = 1, buffer_ms: int = 40):
        super().__init__()
        sd = _sd()
        try:
            self.stream = sd.OutputStream(
                device=device,
                samplerate=rate,
                channels=channels,
                dtype="float32",
                blocksize=rate // 100,
                latency=buffer_ms / 1000,
                extra_settings=_extra(sd, device),
            )
            self.stream.start()
        except Exception as exc:
            raise AudioBackendError(f"Ouverture de la sortie impossible : {exc}") from exc

    def write(self, data: np.ndarray) -> None:
        try:
            self.stream.write(np.ascontiguousarray(data, dtype=np.float32).reshape(-1, 1))
        except Exception as exc:
            raise DeviceDisconnectedError(f"Écriture audio interrompue : {exc}") from exc


class PollingDeviceWatcher:
    """Windows : interroge la liste des périphériques toutes les 3 s (pas d'évènements comme pactl)."""

    def __init__(self, devices: WindowsDeviceManager, on_change, interval: float = 3.0):
        self.devices, self.on_change, self.interval = devices, on_change, interval
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None

    def start(self) -> None:
        if self._thread:
            return
        self._stop.clear()
        self._thread = threading.Thread(target=self._run, name="device-poll", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()
        self._thread = None

    def _run(self) -> None:
        last = None
        while not self._stop.wait(self.interval):
            try:
                now = {d.name for d in self.devices.inputs(include_voxshift=True)} | {
                    d.name for d in self.devices.outputs(include_voxshift=True)
                }
            except AudioBackendError:
                continue
            if last is not None and now != last:
                self.on_change([("change", "device", -1)])
            last = now
