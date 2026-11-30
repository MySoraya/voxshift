"""Sortie console en UTF-8, quel que soit le système."""

from __future__ import annotations

import contextlib
import sys


def configure_console() -> None:
    """Passe stdout/stderr en UTF-8 (caractère non affichable remplacé, jamais d'erreur).

    La console Windows est en cp1252 par défaut : afficher « → » y lève ``UnicodeEncodeError``.
    Dans une application Windows sans console, ces flux valent ``None``.
    """
    for stream in (sys.stdout, sys.stderr):
        reconfigure = getattr(stream, "reconfigure", None)
        if reconfigure is not None:
            with contextlib.suppress(ValueError, OSError):
                reconfigure(encoding="utf-8", errors="replace")
