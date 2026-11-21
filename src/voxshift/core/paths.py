"""Résolution des chemins de VoxShift.

VoxShift s'installe dans son propre dossier (le dépôt). Tous les fichiers qu'il
produit restent dans ce dossier : configuration utilisateur, modèles, journaux,
état d'exécution. La variable d'environnement ``VOXSHIFT_HOME`` permet de
déplacer cette racine (utile pour les tests).
"""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path


def _detect_root() -> Path:
    env = os.environ.get("VOXSHIFT_HOME")
    if env:
        return Path(env).expanduser().resolve()
    # src/voxshift/core/paths.py -> racine du dépôt = parents[3]
    candidate = Path(__file__).resolve().parents[3]
    if (candidate / "config" / "default.yaml").is_file():
        return candidate
    # Installation hors dépôt : repli sur les dossiers XDG.
    data_home = Path(os.environ.get("XDG_DATA_HOME", "~/.local/share")).expanduser()
    return (data_home / "voxshift").resolve()


@dataclass(frozen=True)
class Paths:
    root: Path

    @property
    def config_dir(self) -> Path:
        return self.root / "config"

    @property
    def default_config(self) -> Path:
        return self.config_dir / "default.yaml"

    @property
    def user_config(self) -> Path:
        return self.config_dir / "user.yaml"

    @property
    def builtin_voices_dir(self) -> Path:
        return self.config_dir / "voices"

    @property
    def models_manifest(self) -> Path:
        return self.config_dir / "models_manifest.yaml"

    @property
    def models_dir(self) -> Path:
        return self.root / "models"

    @property
    def user_voices_dir(self) -> Path:
        """Voix importées par l'utilisateur (modèles RVC + fiche de consentement)."""
        return self.models_dir / "voices"

    @property
    def logs_dir(self) -> Path:
        return self.root / "logs"

    @property
    def run_dir(self) -> Path:
        return self.root / "run"

    @property
    def samples_dir(self) -> Path:
        return self.root / "assets" / "samples"

    @property
    def plugins_dir(self) -> Path:
        return self.root / "plugins"

    def ensure(self) -> "Paths":
        for d in (self.models_dir, self.user_voices_dir, self.logs_dir, self.run_dir):
            d.mkdir(parents=True, exist_ok=True)
        return self


_paths: Paths | None = None


def get_paths() -> Paths:
    global _paths
    if _paths is None:
        _paths = Paths(_detect_root())
    return _paths


def set_root(root: Path) -> Paths:
    """Force la racine (tests)."""
    global _paths
    _paths = Paths(Path(root).resolve())
    return _paths
