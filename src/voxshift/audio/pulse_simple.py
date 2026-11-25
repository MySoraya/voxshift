"""Liaison ctypes minimale vers ``libpulse-simple`` (API « simple » de PulseAudio).

Pourquoi : ``sounddevice`` exige PortAudio (paquet système absent ici) et ne
permet pas de désigner un périphérique PipeWire par son nom. L'API simple de
PulseAudio, servie nativement par ``pipewire-pulse``, permet d'ouvrir un flux
d'enregistrement ou de lecture sur un périphérique nommé avec une taille de
tampon maîtrisée — exactement ce qu'il faut pour le micro virtuel.

Les appels ctypes relâchent le GIL : une lecture bloquante n'empêche pas les
autres threads Python de travailler.
"""

from __future__ import annotations

import ctypes
import ctypes.util
import threading

import numpy as np

from voxshift.core.exceptions import AudioBackendError, DeviceDisconnectedError

PA_STREAM_PLAYBACK = 1
PA_STREAM_RECORD = 2
PA_SAMPLE_FLOAT32LE = 5
_UINT32_MAX = 0xFFFFFFFF


class _SampleSpec(ctypes.Structure):
    _fields_ = [("format", ctypes.c_int), ("rate", ctypes.c_uint32), ("channels", ctypes.c_uint8)]


class _BufferAttr(ctypes.Structure):
    _fields_ = [
        ("maxlength", ctypes.c_uint32),
        ("tlength", ctypes.c_uint32),
        ("prebuf", ctypes.c_uint32),
        ("minreq", ctypes.c_uint32),
        ("fragsize", ctypes.c_uint32),
    ]


_lib = None
_libpulse = None
_lib_lock = threading.Lock()


def _load():
    global _lib, _libpulse
    with _lib_lock:
        if _lib is not None:
            return _lib
        name = ctypes.util.find_library("pulse-simple") or "libpulse-simple.so.0"
        try:
            lib = ctypes.CDLL(name)
            libpulse = ctypes.CDLL(ctypes.util.find_library("pulse") or "libpulse.so.0")
        except OSError as exc:
            raise AudioBackendError(
                "Bibliothèque libpulse-simple introuvable.",
                hint="Installez le paquet libpulse0 (présent par défaut sur Ubuntu).",
            ) from exc
        lib.pa_simple_new.restype = ctypes.c_void_p
        lib.pa_simple_new.argtypes = [
            ctypes.c_char_p,
            ctypes.c_char_p,
            ctypes.c_int,
            ctypes.c_char_p,
            ctypes.c_char_p,
            ctypes.POINTER(_SampleSpec),
            ctypes.c_void_p,
            ctypes.POINTER(_BufferAttr),
            ctypes.POINTER(ctypes.c_int),
        ]
        lib.pa_simple_read.restype = ctypes.c_int
        lib.pa_simple_read.argtypes = [ctypes.c_void_p, ctypes.c_void_p, ctypes.c_size_t, ctypes.POINTER(ctypes.c_int)]
        lib.pa_simple_write.restype = ctypes.c_int
        lib.pa_simple_write.argtypes = [ctypes.c_void_p, ctypes.c_void_p, ctypes.c_size_t, ctypes.POINTER(ctypes.c_int)]
        lib.pa_simple_get_latency.restype = ctypes.c_uint64
        lib.pa_simple_get_latency.argtypes = [ctypes.c_void_p, ctypes.POINTER(ctypes.c_int)]
        lib.pa_simple_flush.restype = ctypes.c_int
        lib.pa_simple_flush.argtypes = [ctypes.c_void_p, ctypes.POINTER(ctypes.c_int)]
        lib.pa_simple_drain.restype = ctypes.c_int
        lib.pa_simple_drain.argtypes = [ctypes.c_void_p, ctypes.POINTER(ctypes.c_int)]
        lib.pa_simple_free.restype = None
        lib.pa_simple_free.argtypes = [ctypes.c_void_p]
        libpulse.pa_strerror.restype = ctypes.c_char_p
        libpulse.pa_strerror.argtypes = [ctypes.c_int]
        _lib, _libpulse = lib, libpulse
        return lib


def available() -> bool:
    try:
        _load()
        return True
    except AudioBackendError:
        return False


def _strerror(code: int) -> str:
    _load()
    msg = _libpulse.pa_strerror(code)
    return msg.decode("utf-8", "replace") if msg else f"erreur {code}"


class _PulseStream:
    direction = 0

    def __init__(
        self, device: str | None, rate: int, channels: int, app_name: str, stream_name: str, attr: _BufferAttr
    ):
        lib = _load()
        self.rate = int(rate)
        self.channels = int(channels)
        self.device = device
        ss = _SampleSpec(PA_SAMPLE_FLOAT32LE, self.rate, self.channels)
        err = ctypes.c_int(0)
        self._handle = lib.pa_simple_new(
            None,
            app_name.encode(),
            self.direction,
            device.encode() if device else None,
            stream_name.encode(),
            ctypes.byref(ss),
            None,
            ctypes.byref(attr),
            ctypes.byref(err),
        )
        if not self._handle:
            raise AudioBackendError(
                f"Ouverture du flux audio impossible ({device or 'défaut'}) : {_strerror(err.value)}",
                hint="Vérifiez que PipeWire/PulseAudio fonctionne et que le périphérique existe (écran Diagnostic).",
            )
        self._lib = lib
        self._closed = False
        self._lock = threading.Lock()

    def latency_s(self) -> float:
        if self._closed:
            return 0.0
        err = ctypes.c_int(0)
        us = self._lib.pa_simple_get_latency(self._handle, ctypes.byref(err))
        return us / 1e6 if us != ctypes.c_uint64(-1).value else 0.0

    def close(self) -> None:
        with self._lock:
            if not self._closed:
                self._closed = True
                self._lib.pa_simple_free(self._handle)
                self._handle = None

    @property
    def closed(self) -> bool:
        return self._closed

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.close()


class PulseCapture(_PulseStream):
    """Flux d'enregistrement float32. ``read(n)`` renvoie (n, canaux) ou (n,) si mono."""

    direction = PA_STREAM_RECORD

    def __init__(
        self,
        device: str | None,
        rate: int = 48000,
        channels: int = 1,
        fragment_frames: int = 480,
        app_name: str = "VoxShift",
        stream_name: str = "VoxShift — capture micro",
    ):
        attr = _BufferAttr(_UINT32_MAX, _UINT32_MAX, _UINT32_MAX, _UINT32_MAX, fragment_frames * 4 * channels)
        super().__init__(device, rate, channels, app_name, stream_name, attr)

    def read(self, frames: int) -> np.ndarray:
        buf = np.empty(frames * self.channels, dtype=np.float32)
        err = ctypes.c_int(0)
        if self._closed:
            raise DeviceDisconnectedError("Flux de capture fermé")
        rc = self._lib.pa_simple_read(self._handle, buf.ctypes.data, buf.nbytes, ctypes.byref(err))
        if rc < 0:
            raise DeviceDisconnectedError(f"Lecture audio interrompue : {_strerror(err.value)}")
        return buf if self.channels == 1 else buf.reshape(-1, self.channels)


class PulsePlayback(_PulseStream):
    """Flux de lecture float32 avec un tampon cible ``buffer_ms``."""

    direction = PA_STREAM_PLAYBACK

    def __init__(
        self,
        device: str | None,
        rate: int = 48000,
        channels: int = 1,
        buffer_ms: int = 40,
        app_name: str = "VoxShift",
        stream_name: str = "VoxShift — sortie",
    ):
        tlen = int(rate * buffer_ms / 1000) * 4 * channels
        attr = _BufferAttr(_UINT32_MAX, tlen, _UINT32_MAX, _UINT32_MAX, _UINT32_MAX)
        super().__init__(device, rate, channels, app_name, stream_name, attr)

    def write(self, data: np.ndarray) -> None:
        arr = np.ascontiguousarray(data, dtype=np.float32)
        err = ctypes.c_int(0)
        if self._closed:
            raise DeviceDisconnectedError("Flux de lecture fermé")
        rc = self._lib.pa_simple_write(self._handle, arr.ctypes.data, arr.nbytes, ctypes.byref(err))
        if rc < 0:
            raise DeviceDisconnectedError(f"Écriture audio interrompue : {_strerror(err.value)}")

    def drain(self) -> None:
        if not self._closed:
            err = ctypes.c_int(0)
            self._lib.pa_simple_drain(self._handle, ctypes.byref(err))

    def flush(self) -> None:
        if not self._closed:
            err = ctypes.c_int(0)
            self._lib.pa_simple_flush(self._handle, ctypes.byref(err))
