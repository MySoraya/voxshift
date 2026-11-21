"""Protocole binaire VoxShift distant (TCP, TLS optionnel).

Trame : ``MAGIC(4) | type(1) | longueur(4, big-endian) | charge utile``.

* ``HELLO``  (client → serveur) : JSON ``{"token", "version", "sample_rate", "block_ms", "profile"}``
* ``READY``  (serveur → client) : JSON ``{"engine", "is_ai", "block_frames", "latency_s"}``
* ``AUDIO``  (client → serveur) : float32 little-endian mono, exactement ``block_frames``
* ``RESULT`` (serveur → client) : float32 little-endian mono, même taille
* ``PARAMS`` (client → serveur) : JSON (mise à jour à chaud)
* ``ERROR``  : JSON ``{"message"}``
"""

from __future__ import annotations

import json
import socket
import struct
from typing import Any

import numpy as np

MAGIC = b"VXS1"
HELLO, READY, AUDIO, RESULT, PARAMS, ERROR, BYE = range(1, 8)
MAX_PAYLOAD = 16 * 1024 * 1024
_HDR = struct.Struct(">4sBI")


class ProtocolError(Exception):
    pass


def pack(msg_type: int, payload: bytes) -> bytes:
    if len(payload) > MAX_PAYLOAD:
        raise ProtocolError("charge utile trop grande")
    return _HDR.pack(MAGIC, msg_type, len(payload)) + payload


def pack_json(msg_type: int, obj: dict[str, Any]) -> bytes:
    return pack(msg_type, json.dumps(obj).encode("utf-8"))


def pack_audio(msg_type: int, audio: np.ndarray) -> bytes:
    return pack(msg_type, np.ascontiguousarray(audio, dtype="<f4").tobytes())


def unpack_header(data: bytes) -> tuple[int, int]:
    magic, t, n = _HDR.unpack(data)
    if magic != MAGIC:
        raise ProtocolError("en-tête invalide")
    if n > MAX_PAYLOAD:
        raise ProtocolError("charge utile trop grande")
    return t, n


def recv_exact(sock: socket.socket, n: int) -> bytes:
    buf = bytearray()
    while len(buf) < n:
        chunk = sock.recv(n - len(buf))
        if not chunk:
            raise ConnectionError("connexion fermée")
        buf += chunk
    return bytes(buf)


def recv_msg(sock: socket.socket) -> tuple[int, bytes]:
    t, n = unpack_header(recv_exact(sock, _HDR.size))
    return t, recv_exact(sock, n) if n else b""


def decode_audio(payload: bytes) -> np.ndarray:
    return np.frombuffer(payload, dtype="<f4").astype(np.float32)


def decode_json(payload: bytes) -> dict[str, Any]:
    return json.loads(payload.decode("utf-8"))


HEADER_SIZE = _HDR.size
