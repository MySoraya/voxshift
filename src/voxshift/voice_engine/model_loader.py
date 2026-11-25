"""Chargement sécurisé des modèles.

* Les fichiers PyTorch sont chargés avec ``weights_only=True`` : aucun code
  arbitraire contenu dans un pickle ne peut s'exécuter. Un modèle qui exige
  autre chose que des tenseurs/dictionnaires/listes est refusé.
* L'empreinte SHA-256 est vérifiée lorsqu'elle est connue (manifeste).
* La taille maximale d'un fichier est bornée.
"""

from __future__ import annotations

import hashlib
import logging
import pickle
from pathlib import Path
from typing import Any

from voxshift.core.exceptions import ModelIntegrityError, ModelNotFoundError, ModelSecurityError

log = logging.getLogger(__name__)

MAX_MODEL_BYTES = 2 * 1024**3  # 2 Gio
_HASH_CACHE: dict[tuple[str, float, int], str] = {}


def sha256_file(path: Path, chunk: int = 4 * 1024 * 1024) -> str:
    path = Path(path)
    st = path.stat()
    key = (str(path.resolve()), st.st_mtime, st.st_size)
    if key in _HASH_CACHE:
        return _HASH_CACHE[key]
    h = hashlib.sha256()
    with path.open("rb") as f:
        while True:
            buf = f.read(chunk)
            if not buf:
                break
            h.update(buf)
    digest = h.hexdigest()
    _HASH_CACHE[key] = digest
    return digest


def verify_file(path: Path, expected_sha256: str | None) -> None:
    path = Path(path)
    if not path.is_file():
        raise ModelNotFoundError(
            f"Modèle introuvable : {path}",
            hint="Téléchargez les modèles : ./scripts/start.sh --download-models ou écran Diagnostic.",
        )
    size = path.stat().st_size
    if size > MAX_MODEL_BYTES:
        raise ModelSecurityError(f"Fichier modèle trop volumineux ({size} octets) : {path.name}")
    if expected_sha256:
        actual = sha256_file(path)
        if actual.lower() != expected_sha256.lower():
            raise ModelIntegrityError(
                f"Empreinte SHA-256 invalide pour {path.name}",
                hint=f"Attendu {expected_sha256[:12]}…, obtenu {actual[:12]}…. Supprimez le fichier et retéléchargez-le.",
            )


def safe_torch_load(path: Path, expected_sha256: str | None = None) -> Any:
    """Charge un fichier .pt/.pth/.bin en n'autorisant que des données (pas de code)."""
    import torch

    verify_file(path, expected_sha256)
    import collections
    import typing

    # Liste blanche minimale : conteneurs de données sans comportement exécutable,
    # présents dans certains modèles RVC exportés. Rien d'autre n'est autorisé.
    safe = [typing.OrderedDict, collections.OrderedDict]
    try:
        with torch.serialization.safe_globals(safe):
            return torch.load(str(path), map_location="cpu", weights_only=True)
    except pickle.UnpicklingError as exc:
        raise ModelSecurityError(
            f"{Path(path).name} contient des objets non autorisés et a été refusé.",
            hint="Seuls les modèles composés uniquement de tenseurs sont acceptés (chargement weights_only).",
        ) from exc
    except RuntimeError as exc:
        if "weights_only" in str(exc) or "Unsupported global" in str(exc):
            raise ModelSecurityError(f"{Path(path).name} refusé : {exc}") from exc
        raise
