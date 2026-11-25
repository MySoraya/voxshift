"""Gestion des modèles : manifeste, état d'installation, téléchargement vérifié.

Le téléchargement n'a lieu que sur action explicite de l'utilisateur
(bouton Diagnostic, ``voxshift-cli models download`` ou ``install.sh``).
Il reprend là où il s'est arrêté (en-tête Range), écrit dans un fichier
``.part`` puis renomme atomiquement après vérification SHA-256.
"""

from __future__ import annotations

import logging
import os
import time
import urllib.error
import urllib.request
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path

import yaml

from voxshift import __version__
from voxshift.core.exceptions import ModelError, ModelIntegrityError
from voxshift.voice_engine.model_loader import sha256_file

log = logging.getLogger(__name__)

ProgressCallback = Callable[[str, int, int], None]  # (model_id, octets reçus, octets totaux)


@dataclass
class ModelFile:
    path: str
    url: str
    size: int | None = None
    sha256: str | None = None


@dataclass
class ModelEntry:
    id: str
    title: str
    required: bool
    license: str
    license_url: str = ""
    origin: str = ""
    attribution: str = ""
    files: list[ModelFile] = field(default_factory=list)

    @property
    def total_size(self) -> int:
        return sum(f.size or 0 for f in self.files)


@dataclass
class ModelStatus:
    entry: ModelEntry
    installed: bool
    verified: bool | None  # None = non vérifié (rapide)
    missing_files: list[str]
    problem: str = ""


class ModelManager:
    def __init__(self, manifest_path: Path, models_dir: Path):
        self.models_dir = Path(models_dir)
        self.entries: dict[str, ModelEntry] = {}
        data = yaml.safe_load(Path(manifest_path).read_text(encoding="utf-8")) or {}
        for mid, m in (data.get("models") or {}).items():
            files = [ModelFile(**f) for f in m.get("files", [])]
            self.entries[mid] = ModelEntry(
                id=mid,
                title=m.get("title", mid),
                required=bool(m.get("required", False)),
                license=m.get("license", "inconnue"),
                license_url=m.get("license_url", ""),
                origin=m.get("origin", ""),
                attribution=m.get("attribution", ""),
                files=files,
            )

    # ------------------------------------------------------------------ état
    def file_path(self, rel: str) -> Path:
        return self.models_dir / rel

    def sha_for(self, rel: str) -> str | None:
        for e in self.entries.values():
            for f in e.files:
                if f.path == rel:
                    return f.sha256
        return None

    def status(self, model_id: str, verify: bool = False) -> ModelStatus:
        e = self.entries[model_id]
        missing = []
        problem = ""
        verified: bool | None = None
        for f in e.files:
            p = self.file_path(f.path)
            if not p.is_file():
                missing.append(f.path)
                continue
            if f.size and p.stat().st_size != f.size:
                missing.append(f.path)
                problem = f"taille inattendue pour {f.path}"
        if not missing and verify:
            verified = True
            for f in e.files:
                if f.sha256 and sha256_file(self.file_path(f.path)) != f.sha256:
                    verified = False
                    problem = f"empreinte SHA-256 invalide : {f.path}"
        return ModelStatus(e, installed=not missing, verified=verified, missing_files=missing, problem=problem)

    def all_status(self, verify: bool = False) -> list[ModelStatus]:
        return [self.status(m, verify) for m in self.entries]

    def is_installed(self, model_id: str) -> bool:
        return model_id in self.entries and self.status(model_id).installed

    # ----------------------------------------------------------- téléchargement
    def download(
        self,
        model_id: str,
        progress: ProgressCallback | None = None,
        retries: int = 30,
        cancel: Callable[[], bool] | None = None,
    ) -> None:
        if model_id not in self.entries:
            raise ModelError(f"Modèle inconnu : {model_id}")
        entry = self.entries[model_id]
        total = entry.total_size
        done_before = 0
        for f in entry.files:
            dest = self.file_path(f.path)
            if (
                dest.is_file()
                and (f.size is None or dest.stat().st_size == f.size)
                and (f.sha256 is None or sha256_file(dest) == f.sha256)
            ):
                done_before += f.size or 0
                continue
            self._download_file(model_id, f, dest, retries, progress, done_before, total, cancel)
            done_before += f.size or 0
        if progress:
            progress(model_id, total, total)

    def _download_file(
        self, model_id: str, f: ModelFile, dest: Path, retries: int, progress, offset: int, total: int, cancel
    ) -> None:
        dest.parent.mkdir(parents=True, exist_ok=True)
        part = dest.with_suffix(dest.suffix + ".part")
        attempt = 0
        while True:
            if cancel and cancel():
                raise ModelError("Téléchargement annulé")
            have = part.stat().st_size if part.exists() else 0
            req = urllib.request.Request(f.url, headers={"User-Agent": f"VoxShift/{__version__}"})
            if have:
                req.add_header("Range", f"bytes={have}-")
            try:
                with urllib.request.urlopen(req, timeout=30) as resp:
                    mode = "ab" if have and resp.status == 206 else "wb"
                    if mode == "wb":
                        have = 0
                    with part.open(mode) as out:
                        last = time.monotonic()
                        while True:
                            if cancel and cancel():
                                raise ModelError("Téléchargement annulé")
                            chunk = resp.read(1 << 16)
                            if not chunk:
                                break
                            out.write(chunk)
                            have += len(chunk)
                            if progress and time.monotonic() - last > 0.25:
                                progress(model_id, offset + have, total)
                                last = time.monotonic()
                if f.size is None or have >= f.size:
                    break
            except (urllib.error.URLError, TimeoutError, ConnectionError, OSError) as exc:
                if isinstance(exc, urllib.error.HTTPError) and exc.code == 416:
                    part.unlink(missing_ok=True)
                attempt += 1
                if attempt > retries:
                    raise ModelError(
                        f"Échec du téléchargement de {f.path} : {exc}",
                        hint="Vérifiez la connexion puis relancez : le téléchargement reprendra.",
                    ) from exc
                wait = min(30, 2 * attempt)
                log.warning("Téléchargement interrompu (%s), nouvelle tentative dans %d s", exc, wait)
                time.sleep(wait)
        if f.sha256:
            actual = sha256_file(part)
            if actual != f.sha256:
                part.unlink(missing_ok=True)
                raise ModelIntegrityError(
                    f"Empreinte invalide pour {f.path} (fichier supprimé)", hint="Relancez le téléchargement."
                )
        os.replace(part, dest)
        log.info("Modèle installé : %s", f.path)
