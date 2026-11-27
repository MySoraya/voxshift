"""Résolution des chemins de VoxShift.

Deux racines :

* **ressources** (lecture seule) : configuration par défaut, voix intégrées, manifeste des modèles,
  extraits de démonstration ;
* **données** (écriture) : réglages utilisateur, modèles téléchargés, voix importées, journaux,
  état d'exécution, registre d'audit.

Installation depuis le dépôt (Linux) : les deux racines sont le dossier du dépôt. Application empaquetée
(Windows, PyInstaller) : ressources dans le dossier du programme, données dans ``%LOCALAPPDATA%\\VoxShift``
(un programme installé ne peut pas écrire dans son propre dossier). ``VOXSHIFT_HOME`` force une racine
unique (tests).
"""

from __future__ import annotations

import os
import sys
from dataclasses import dataclass
from pathlib import Path


def _frozen_resources() -> Path | None:
    if getattr(sys, "frozen", False):
        base = Path(getattr(sys, "_MEIPASS", Path(sys.executable).parent))
        return base if (base / "config" / "default.yaml").is_file() else Path(sys.executable).parent
    return None


def _user_data_dir() -> Path:
    if sys.platform == "win32":
        return Path(os.environ.get("LOCALAPPDATA", Path.home() / "AppData" / "Local")) / "VoxShift"
    return Path(os.environ.get("XDG_DATA_HOME", "~/.local/share")).expanduser() / "voxshift"


def _detect() -> tuple[Path, Path]:
    env = os.environ.get("VOXSHIFT_HOME")
    if env:
        root = Path(env).expanduser().resolve()
        return root, root
    frozen = _frozen_resources()
    if frozen is not None:
        return frozen, _user_data_dir()
    candidate = Path(__file__).resolve().parents[3]  # src/voxshift/core/paths.py -> dépôt
    if (candidate / "config" / "default.yaml").is_file():
        return candidate, candidate
    data = _user_data_dir()
    return data, data


@dataclass(frozen=True)
class Paths:
    root: Path
    data: Path | None = None

    @property
    def data_root(self) -> Path:
        return self.data or self.root

    # ----------------------------------------------------------- ressources
    @property
    def config_dir(self) -> Path:
        return self.root / "config"

    @property
    def default_config(self) -> Path:
        return self.config_dir / "default.yaml"

    @property
    def builtin_voices_dir(self) -> Path:
        return self.config_dir / "voices"

    @property
    def models_manifest(self) -> Path:
        return self.config_dir / "models_manifest.yaml"

    @property
    def samples_dir(self) -> Path:
        return self.root / "assets" / "samples"

    # -------------------------------------------------------------- données
    @property
    def user_config(self) -> Path:
        return self.data_root / "config" / "user.yaml"

    @property
    def models_dir(self) -> Path:
        return self.data_root / "models"

    @property
    def user_voices_dir(self) -> Path:
        """Voix importées par l'utilisateur (modèles RVC ou empreintes + fiche de consentement)."""
        return self.models_dir / "voices"

    @property
    def logs_dir(self) -> Path:
        return self.data_root / "logs"

    @property
    def run_dir(self) -> Path:
        return self.data_root / "run"

    @property
    def audit_dir(self) -> Path:
        return self.data_root / "audit"

    @property
    def plugins_dir(self) -> Path:
        return self.data_root / "plugins"

    def ensure(self) -> Paths:
        for d in (
            self.models_dir,
            self.user_voices_dir,
            self.logs_dir,
            self.run_dir,
            self.audit_dir,
            self.user_config.parent,
        ):
            d.mkdir(parents=True, exist_ok=True)
        return self


_paths: Paths | None = None


def get_paths() -> Paths:
    global _paths
    if _paths is None:
        root, data = _detect()
        _paths = Paths(root, None if data == root else data)
    return _paths


def set_root(root: Path) -> Paths:
    """Force une racine unique (tests)."""
    global _paths
    _paths = Paths(Path(root).resolve())
    return _paths
