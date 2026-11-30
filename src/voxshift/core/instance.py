"""Suivi de l'instance VoxShift en cours (fichier pid).

Un numéro de processus peut être réattribué à un autre programme (redémarrage, plantage) : il n'est
jamais utilisé sans vérifier que le processus est bien VoxShift, pour ne pas envoyer un signal
d'arrêt à une application sans rapport.
"""

from __future__ import annotations

import os
from pathlib import Path, PureWindowsPath

import psutil

_PROGRAMS = {"voxshift", "voxshift-cli"}


def is_voxshift(pid: int) -> bool:
    try:
        cmdline = psutil.Process(pid).cmdline()
    except (psutil.Error, ValueError, OverflowError):
        return False
    # Programme, script lancé par Python, ou « python -m voxshift » : dans les 3 premiers arguments.
    return any(PureWindowsPath(arg).name.lower().removesuffix(".exe") in _PROGRAMS for arg in cmdline[:3])


def running_pid(pid_file: Path) -> int | None:
    """Numéro de l'instance active, ou ``None`` (aucune, ou fichier pid obsolète)."""
    try:
        pid = int(pid_file.read_text(encoding="utf-8").strip())
    except (OSError, ValueError):
        return None
    return pid if is_voxshift(pid) else None


def claim(pid_file: Path) -> None:
    pid_file.write_text(str(os.getpid()), encoding="utf-8")


def release(pid_file: Path) -> None:
    """Supprime le fichier pid s'il désigne bien le processus courant."""
    try:
        if pid_file.read_text(encoding="utf-8").strip() == str(os.getpid()):
            pid_file.unlink()
    except OSError:
        pass
