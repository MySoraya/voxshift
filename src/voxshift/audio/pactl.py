"""Enveloppe de ``pactl`` (outil de contrôle PulseAudio, servi par pipewire-pulse).

Toutes les commandes sont lancées avec ``LC_ALL=C.UTF-8`` (libellés anglais
stables, descriptions UTF-8 intactes) et un délai maximal.

Note : la sortie JSON de pactl 16.1 (Ubuntu 24.04) remplace toute chaîne
contenant un caractère non-ASCII par ``(null)`` (« Invalid non-ASCII
character »). Les descriptions françaises (« Stéréo analogique ») seraient
perdues : on analyse donc la sortie texte, plus robuste.
"""

from __future__ import annotations

import logging
import os
import re
import shutil
import subprocess
from typing import Any

from voxshift.core.exceptions import AudioBackendError

log = logging.getLogger(__name__)


class Pactl:
    def __init__(self, binary: str | None = None, timeout: float = 8.0):
        self.binary = binary or shutil.which("pactl")
        self.timeout = timeout

    @property
    def available(self) -> bool:
        return bool(self.binary)

    def _env(self) -> dict[str, str]:
        env = dict(os.environ)
        env["LC_ALL"] = "C.UTF-8"
        env["LANG"] = "C.UTF-8"
        return env

    def run(self, *args: str, check: bool = True) -> str:
        if not self.binary:
            raise AudioBackendError(
                "pactl est introuvable.", hint="Installez pulseaudio-utils : sudo apt install pulseaudio-utils"
            )
        try:
            proc = subprocess.run(
                [self.binary, *args], capture_output=True, text=True, timeout=self.timeout, env=self._env()
            )
        except subprocess.TimeoutExpired as exc:
            raise AudioBackendError(
                f"pactl {' '.join(args)} ne répond pas",
                hint="Le serveur audio est peut-être bloqué : systemctl --user restart pipewire pipewire-pulse",
            ) from exc
        if check and proc.returncode != 0:
            raise AudioBackendError(
                f"pactl {' '.join(args[:2])} a échoué : {proc.stderr.strip() or proc.stdout.strip()}"
            )
        return proc.stdout

    # ------------------------------------------------------------ inventaire
    def server_info(self) -> dict[str, str]:
        info: dict[str, str] = {}
        for line in self.run("info").splitlines():
            if ":" in line:
                k, v = line.split(":", 1)
                info[k.strip()] = v.strip()
        return info

    def sources(self) -> list[dict[str, Any]]:
        return parse_list(self.run("list", "sources"))

    def sinks(self) -> list[dict[str, Any]]:
        return parse_list(self.run("list", "sinks"))

    def modules(self) -> list[dict[str, Any]]:
        return parse_list(self.run("list", "modules"))

    def source_outputs(self) -> list[dict[str, Any]]:
        return parse_list(self.run("list", "source-outputs"))

    def move_source_output(self, index: int, source: str) -> None:
        self.run("move-source-output", str(index), source)

    def modules_short(self) -> list[dict[str, Any]]:
        """``pactl list short modules`` : identifiant, nom, arguments (une ligne par module)."""
        out = []
        for line in self.run("list", "short", "modules").splitlines():
            parts = line.split("\t", 2)
            if len(parts) >= 2 and parts[0].isdigit():
                out.append({"index": int(parts[0]), "name": parts[1], "argument": parts[2] if len(parts) > 2 else ""})
        return out

    def default_source(self) -> str:
        return self.run("get-default-source").strip()

    def default_sink(self) -> str:
        return self.run("get-default-sink").strip()

    def set_default_source(self, name: str) -> None:
        self.run("set-default-source", name)

    def set_default_sink(self, name: str) -> None:
        self.run("set-default-sink", name)

    # --------------------------------------------------------------- modules
    def load_module(self, name: str, *args: str) -> int:
        out = self.run("load-module", name, *args).strip()
        try:
            return int(out.splitlines()[-1])
        except (ValueError, IndexError) as exc:
            raise AudioBackendError(f"Identifiant de module inattendu : {out!r}") from exc

    def unload_module(self, module_id: int) -> None:
        self.run("unload-module", str(module_id), check=False)

    def subscribe(self) -> subprocess.Popen:
        if not self.binary:
            raise AudioBackendError("pactl est introuvable.")
        return subprocess.Popen(
            [self.binary, "subscribe"],
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            text=True,
            env=self._env(),
            bufsize=1,
        )


_HEADER = re.compile(r"^(\w[\w ]*) #(\d+)\s*$")
_PROP = re.compile(r'^\t\t([^=]+?) = "(.*)"\s*$')


def parse_list(text: str) -> list[dict[str, Any]]:
    """Analyse la sortie de ``pactl list <type>``.

    Renvoie une liste de dictionnaires : ``index``, ``kind``, champs de premier
    niveau en minuscules avec ``_`` (``name``, ``description``,
    ``monitor_of_sink``, ``sample_specification``…), ``properties`` (dict) et
    ``ports`` (dict nom → description).
    """
    items: list[dict[str, Any]] = []
    cur: dict[str, Any] | None = None
    section: str | None = None
    last_key: str | None = None
    for raw in text.splitlines():
        m = _HEADER.match(raw)
        if m:
            cur = {"kind": m.group(1).lower(), "index": int(m.group(2)), "properties": {}, "ports": {}}
            items.append(cur)
            section, last_key = None, None
            continue
        if cur is None or not raw.strip():
            continue
        if raw.startswith("\t\t"):
            if section == "properties":
                pm = _PROP.match(raw)
                if pm:
                    cur["properties"][pm.group(1).strip()] = pm.group(2)
            elif section == "ports":
                name, _, desc = raw.strip().partition(": ")
                cur["ports"][name] = desc
            continue
        if raw.startswith("\t"):
            key, sep, value = raw.strip().partition(":")
            if not sep:
                continue
            key_n = key.strip().lower().replace(" ", "_")
            value = value.strip()
            if key_n in ("properties", "ports", "formats") and not value:
                section = key_n
                last_key = None
                continue
            section = None
            cur[key_n] = value
            last_key = key_n
            continue
        # Ligne de continuation (argument de module sur plusieurs lignes)
        if last_key:
            cur[last_key] = (cur[last_key] + "\n" + raw.strip()).strip()
    return items
