"""Moteur distant : délègue l'inférence à un serveur VoxShift (ex. machine GPU).

Garde-fous de confidentialité :
* refuse de fonctionner si ``privacy.allow_remote_audio`` n'est pas activé ;
* authentification par jeton partagé ; TLS recommandé hors réseau local ;
* aucun serveur tiers n'est contacté : seul l'hôte configuré par l'utilisateur.
"""

from __future__ import annotations

import contextlib
import logging
import socket
import ssl
import time
from typing import Any

import numpy as np

from voxshift import __version__
from voxshift.core.exceptions import PrivacyError, RemoteEngineError
from voxshift.remote import protocol as P
from voxshift.voice_engine.base import StreamSettings, VoiceEngine

log = logging.getLogger(__name__)


class RemoteEngine(VoiceEngine):
    name = "remote"
    display_name = "Serveur distant (IA)"
    is_ai = True

    def __init__(self, settings: StreamSettings, remote_cfg, profile_payload: dict[str, Any], privacy_cfg=None):
        super().__init__(settings)
        if privacy_cfg is not None and not privacy_cfg.allow_remote_audio:
            raise PrivacyError("Mode distant non autorisé dans les paramètres de confidentialité.")
        self.cfg = remote_cfg
        self.payload = dict(profile_payload)
        self.sock: socket.socket | None = None
        self.server_info: dict[str, Any] = {}
        self._latency = settings.block_frames / settings.sample_rate
        self.rtt_ms = 0.0

    def _connect(self) -> None:
        c = self.cfg
        if not c.token:
            raise RemoteEngineError(
                "Jeton du serveur distant non configuré.", hint="Paramètres > Moteur > Serveur distant."
            )
        try:
            raw = socket.create_connection((c.host, int(c.port)), timeout=c.timeout_ms / 1000)
        except OSError as exc:
            raise RemoteEngineError(f"Serveur distant injoignable ({c.host}:{c.port}) : {exc}") from exc
        raw.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
        if c.use_tls:
            ctx = ssl.create_default_context(cafile=c.ca_file or None)
            sock = ctx.wrap_socket(raw, server_hostname=c.host)
        else:
            sock = raw
        sock.settimeout(c.timeout_ms / 1000)
        sock.sendall(
            P.pack_json(
                P.HELLO,
                {
                    "token": c.token,
                    "version": __version__,
                    "sample_rate": self.settings.sample_rate,
                    "block_ms": self.settings.block_ms,
                    "crossfade_ms": self.settings.crossfade_ms,
                    "extra_context_ms": self.settings.extra_context_ms,
                    **self.payload,
                },
            )
        )
        t, data = P.recv_msg(sock)
        if t == P.ERROR:
            sock.close()
            raise RemoteEngineError(f"Serveur distant : {P.decode_json(data).get('message')}")
        if t != P.READY:
            sock.close()
            raise RemoteEngineError("Réponse inattendue du serveur distant")
        self.server_info = P.decode_json(data)
        if int(self.server_info.get("block_frames", 0)) != self.block_frames:
            sock.close()
            raise RemoteEngineError("Taille de bloc incompatible avec le serveur distant")
        self._latency = float(self.server_info.get("latency_s", self._latency))
        self.sock = sock
        log.info("Connecté au serveur distant %s:%s (%s)", c.host, c.port, self.server_info.get("engine"))

    def configure(self, params: dict[str, Any]) -> None:
        if self.sock is None:
            self.payload["params"] = {**self.payload.get("params", {}), **params}
            self._connect()
        else:
            self.sock.sendall(P.pack_json(P.PARAMS, params))

    def process(self, block: np.ndarray) -> np.ndarray:
        if self.sock is None:
            self._connect()
        t0 = time.perf_counter()
        try:
            self.sock.sendall(P.pack_audio(P.AUDIO, block))
            t, data = P.recv_msg(self.sock)
        except (OSError, ConnectionError, P.ProtocolError) as exc:
            self.close()
            raise RemoteEngineError(f"Liaison distante interrompue : {exc}") from exc
        if t == P.ERROR:
            raise RemoteEngineError(P.decode_json(data).get("message", "erreur distante"))
        self.rtt_ms = (time.perf_counter() - t0) * 1000
        out = P.decode_audio(data)
        if len(out) != len(block):
            raise RemoteEngineError("Bloc de taille incorrecte reçu du serveur")
        return out

    @property
    def algorithmic_latency_s(self) -> float:
        return self._latency

    def warmup(self) -> None:
        pass  # le serveur s'amorce lui-même

    def reset(self) -> None:
        pass

    def close(self) -> None:
        if self.sock is not None:
            with contextlib.suppress(OSError):
                self.sock.sendall(P.pack(P.BYE, b""))
            try:
                self.sock.close()
            finally:
                self.sock = None
