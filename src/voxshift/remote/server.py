"""Serveur d'inférence VoxShift (à lancer sur une machine GPU que vous contrôlez).

    voxshift-server --host 0.0.0.0 --port 8765 --token <secret> [--cert c.pem --key k.pem]

Chaque connexion obtient son propre moteur (état de flux indépendant). Le
serveur ne journalise aucune donnée audio et ne stocke rien sur disque.
"""

from __future__ import annotations

import argparse
import hmac
import logging
import socket
import socketserver
import ssl
import sys
import threading

from voxshift.core.console import configure_console
from voxshift.core.logging import setup_logging
from voxshift.core.paths import get_paths
from voxshift.remote import protocol as P

log = logging.getLogger("voxshift.server")


class _Handler(socketserver.BaseRequestHandler):
    server: InferenceServer

    def handle(self) -> None:
        sock: socket.socket = self.request
        sock.settimeout(30)
        peer = f"{self.client_address[0]}:{self.client_address[1]}"
        engine = None
        try:
            t, data = P.recv_msg(sock)
            if t != P.HELLO:
                sock.sendall(P.pack_json(P.ERROR, {"message": "HELLO attendu"}))
                return
            hello = P.decode_json(data)
            if not hmac.compare_digest(str(hello.get("token", "")), self.server.token):
                log.warning("Connexion refusée (jeton invalide) depuis %s", peer)
                sock.sendall(P.pack_json(P.ERROR, {"message": "jeton invalide"}))
                return
            try:
                engine = self.server.make_engine(hello)
            except Exception as exc:
                log.exception("Création du moteur impossible")
                sock.sendall(P.pack_json(P.ERROR, {"message": str(exc)}))
                return
            sock.sendall(
                P.pack_json(
                    P.READY,
                    {
                        "engine": engine.name,
                        "is_ai": engine.is_ai,
                        "block_frames": engine.block_frames,
                        "latency_s": engine.algorithmic_latency_s,
                    },
                )
            )
            log.info("Client %s connecté (%s, bloc %d)", peer, engine.display_name, engine.block_frames)
            while True:
                t, data = P.recv_msg(sock)
                if t == P.AUDIO:
                    block = P.decode_audio(data)
                    if len(block) != engine.block_frames:
                        sock.sendall(P.pack_json(P.ERROR, {"message": "taille de bloc invalide"}))
                        continue
                    sock.sendall(P.pack_audio(P.RESULT, engine.process(block)))
                elif t == P.PARAMS:
                    engine.update_params(P.decode_json(data))
                elif t == P.BYE:
                    break
        except (TimeoutError, ConnectionError, OSError, P.ProtocolError) as exc:
            log.info("Client %s déconnecté (%s)", peer, exc)
        finally:
            if engine is not None:
                engine.close()


class InferenceServer(socketserver.ThreadingTCPServer):
    daemon_threads = True
    allow_reuse_address = True

    def __init__(self, addr, token: str, ssl_ctx: ssl.SSLContext | None = None, app=None):
        if not token or len(token) < 12:
            raise ValueError("Un jeton d'au moins 12 caractères est obligatoire")
        self.token = token
        self.ssl_ctx = ssl_ctx
        self._app = app
        self._app_lock = threading.Lock()
        super().__init__(addr, _Handler)

    def get_request(self):
        sock, addr = super().get_request()
        sock.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
        if self.ssl_ctx:
            sock = self.ssl_ctx.wrap_socket(sock, server_side=True)
        return sock, addr

    @property
    def app(self):
        with self._app_lock:
            if self._app is None:
                from voxshift.app.application import VoxShiftApplication

                self._app = VoxShiftApplication()
            return self._app

    def make_engine(self, hello: dict):
        from voxshift.voice_engine.base import StreamSettings

        app = self.app
        prof = app.voices.get(str(hello.get("profile_id") or app.config.engine.default_profile))
        spec = app.voices.engine_spec(prof, override_engine=None if prof.engine != "remote" else "rvc")
        if spec.engine == "remote":  # le serveur exécute toujours localement
            spec = app.voices.engine_spec(prof, override_engine="rvc")
        spec.params.update(hello.get("params") or {})
        spec.block_ms = int(hello.get("block_ms") or 250)
        app.converter.sample_rate = int(hello.get("sample_rate", 48000))
        app.converter.crossfade_ms = int(hello.get("crossfade_ms", 50))
        app.converter.extra_context_ms = int(hello.get("extra_context_ms", 1000))
        settings = app.converter.settings_for(spec)
        assert isinstance(settings, StreamSettings)
        return app.build_engine(spec)


def main(argv: list[str] | None = None) -> int:
    configure_console()
    ap = argparse.ArgumentParser(prog="voxshift-server", description="Serveur d'inférence VoxShift")
    ap.add_argument("--host", default="127.0.0.1")
    ap.add_argument("--port", type=int, default=8765)
    ap.add_argument("--token", required=True, help="secret partagé (≥ 12 caractères)")
    ap.add_argument("--cert", help="certificat TLS (PEM)")
    ap.add_argument("--key", help="clé privée TLS (PEM)")
    args = ap.parse_args(argv)
    setup_logging(get_paths().logs_dir, "INFO")
    ctx = None
    if args.cert and args.key:
        ctx = ssl.create_default_context(ssl.Purpose.CLIENT_AUTH)
        ctx.load_cert_chain(args.cert, args.key)
    elif args.host not in ("127.0.0.1", "localhost", "::1"):
        log.warning("Serveur exposé sans TLS : la voix circulera en clair sur le réseau")
    srv = InferenceServer((args.host, args.port), args.token, ctx)
    log.info("Serveur VoxShift en écoute sur %s:%d (TLS : %s)", args.host, args.port, "oui" if ctx else "non")
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        srv.server_close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
