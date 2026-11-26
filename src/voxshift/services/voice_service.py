"""Bibliothèque vocale : profils, import de modèles, consentement, préécoute.

Un profil (fichier YAML) décrit une voix :

.. code-block:: yaml

    id: naturel-feminin
    name: Féminin naturel
    category: Féminin
    description: ...
    engine: rvc            # moteur (registre) : rvc | dsp | passthrough | remote | extension
    model: rvc-base-40k    # identifiant du manifeste, ou chemin relatif à models/voices/<id>/
    params: {...}          # paramètres du moteur
    fallback: {engine: dsp, params: {...}}
    identity: anonymous-corpus | synthetic | real-person
    consent: {...}         # obligatoire si identity = real-person

Les profils intégrés sont dans ``config/voices/`` ; les voix importées par
l'utilisateur dans ``models/voices/<id>/`` (``profile.yaml`` + modèle).
"""

from __future__ import annotations

import datetime as dt
import logging
import re
import shutil
import threading
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any

import numpy as np
import yaml

from voxshift.core.events import EventBus, EventType
from voxshift.core.exceptions import ConsentRequiredError, VoxShiftError
from voxshift.voice_engine.converter import EngineSpec
from voxshift.voice_engine.engines.rvc.engine import RVCModelPaths
from voxshift.voice_engine.model_manager import ModelManager

log = logging.getLogger(__name__)

CATEGORIES = ["Féminin", "Masculin", "Grave", "Aigu", "Robotique", "Anonymisation", "Naturel personnalisé", "Original"]
IDENTITIES = {"anonymous-corpus", "synthetic", "real-person", "self", "none"}
_ID_RE = re.compile(r"^[a-z0-9][a-z0-9\-_]{1,62}$")

CONSENT_TEXT = (
    "Je certifie que la personne dont la voix a servi à créer ce modèle a donné son consentement "
    "explicite, libre et éclairé à cette utilisation, qu'elle peut le retirer à tout moment, et que "
    "je n'utiliserai pas cette voix pour me faire passer pour elle ou pour tromper un interlocuteur."
)


@dataclass
class Consent:
    subject_name: str
    granted_on: str  # AAAA-MM-JJ
    scope: str
    declared_by: str
    statement: str = CONSENT_TEXT
    evidence_file: str | None = None  # justificatif (copié dans le dossier de la voix)

    def validate(self) -> None:
        missing = [
            k for k in ("subject_name", "granted_on", "scope", "declared_by") if not str(getattr(self, k) or "").strip()
        ]
        if missing:
            raise ConsentRequiredError("Consentement incomplet : " + ", ".join(missing))
        try:
            d = dt.date.fromisoformat(self.granted_on)
        except ValueError as exc:
            raise ConsentRequiredError("Date de consentement invalide (format AAAA-MM-JJ)") from exc
        if d > dt.date.today():
            raise ConsentRequiredError("La date de consentement ne peut pas être dans le futur")


@dataclass
class VoiceProfile:
    id: str
    name: str
    category: str
    description: str
    engine: str
    model: str | None = None
    params: dict[str, Any] = field(default_factory=dict)
    fallback: dict[str, Any] | None = None
    identity: str = "none"
    consent: Consent | None = None
    license: str = ""
    builtin: bool = True
    block_ms: int | None = None
    directory: Path | None = None
    tags: list[str] = field(default_factory=list)

    @property
    def requires_consent(self) -> bool:
        return self.identity == "real-person"

    def check_consent(self) -> None:
        if self.requires_consent:
            if self.consent is None:
                raise ConsentRequiredError(
                    f"La voix « {self.name} » provient d'une personne réelle : son consentement doit être documenté.",
                    hint="Bibliothèque vocale > Importer : remplissez la fiche de consentement.",
                )
            self.consent.validate()

    def to_yaml_dict(self) -> dict[str, Any]:
        d = asdict(self)
        d.pop("builtin", None)
        d.pop("directory", None)
        if self.consent is None:
            d.pop("consent")
        return d


def _profile_from_dict(d: dict[str, Any], builtin: bool, directory: Path | None) -> VoiceProfile:
    consent = d.get("consent")
    prof = VoiceProfile(
        id=str(d["id"]),
        name=str(d.get("name", d["id"])),
        category=str(d.get("category", "Naturel personnalisé")),
        description=str(d.get("description", "")),
        engine=str(d.get("engine", "dsp")),
        model=d.get("model"),
        params=dict(d.get("params") or {}),
        fallback=d.get("fallback"),
        identity=str(d.get("identity", "none")),
        consent=Consent(**consent) if isinstance(consent, dict) else None,
        license=str(d.get("license", "")),
        builtin=builtin,
        block_ms=d.get("block_ms"),
        directory=directory,
        tags=list(d.get("tags") or []),
    )
    if not _ID_RE.match(prof.id):
        raise VoxShiftError(f"Identifiant de voix invalide : {prof.id!r}")
    if prof.identity not in IDENTITIES:
        raise VoxShiftError(f"Champ identity invalide pour {prof.id} : {prof.identity}")
    return prof


def _new_voice_id(name: str, existing, root: Path) -> str:
    base_id = re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")[:40] or "voix"
    vid, i = base_id, 2
    while vid in existing or (root / vid).exists():
        vid, i = f"{base_id}-{i}", i + 1
    return vid


class VoiceService:
    def __init__(self, builtin_dir: Path, user_dir: Path, models: ModelManager, bus: EventBus, config_provider):
        self.builtin_dir = Path(builtin_dir)
        self.user_dir = Path(user_dir)
        self.models = models
        self.bus = bus
        self.config_provider = config_provider  # callable -> VoxShiftConfig
        self.audit = None  # AuditLog facultatif (renseigné par l'application)
        self._lock = threading.RLock()
        self.profiles: dict[str, VoiceProfile] = {}
        self.errors: list[str] = []
        self.reload()

    # ------------------------------------------------------------- catalogue
    def reload(self) -> None:
        with self._lock:
            profiles: dict[str, VoiceProfile] = {}
            errors: list[str] = []
            for path in sorted(self.builtin_dir.glob("*.yaml")):
                self._load_file(path, True, None, profiles, errors)
            if self.user_dir.is_dir():
                for path in sorted(self.user_dir.glob("*/profile.yaml")):
                    self._load_file(path, False, path.parent, profiles, errors)
            self.profiles, self.errors = profiles, errors
        self.bus.publish(EventType.VOICE_LIBRARY_CHANGED, count=len(profiles))

    @staticmethod
    def _load_file(path: Path, builtin: bool, directory: Path | None, out: dict, errors: list) -> None:
        try:
            data = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
            prof = _profile_from_dict(data, builtin, directory)
            if prof.id in out:
                raise VoxShiftError(f"identifiant en double : {prof.id}")
            out[prof.id] = prof
        except Exception as exc:
            msg = f"Profil ignoré ({path.name}) : {exc}"
            log.warning(msg)
            errors.append(msg)

    def list(self, category: str | None = None) -> list[VoiceProfile]:
        with self._lock:
            items = list(self.profiles.values())
        if category:
            items = [p for p in items if p.category == category]
        order = {c: i for i, c in enumerate(CATEGORIES)}
        return sorted(items, key=lambda p: (order.get(p.category, 99), p.name))

    def get(self, profile_id: str) -> VoiceProfile:
        with self._lock:
            if profile_id not in self.profiles:
                raise VoxShiftError(f"Voix inconnue : {profile_id}")
            return self.profiles[profile_id]

    def categories(self) -> list[str]:
        present = {p.category for p in self.profiles.values()}
        return [c for c in CATEGORIES if c in present] + sorted(present - set(CATEGORIES))

    # --------------------------------------------------------- disponibilité
    def model_available(self, prof: VoiceProfile) -> tuple[bool, str]:
        if prof.engine == "openvoice":
            if not self.models.is_installed("openvoice-v2"):
                return False, "modèle OpenVoice V2 non téléchargé"
            if prof.directory is None or not (prof.directory / str(prof.model)).is_file():
                return False, "empreinte vocale absente"
            return True, ""
        if prof.engine in ("llvc", "anon-ia"):
            return (True, "") if self.models.is_installed("llvc") else (False, "modèle LLVC non téléchargé")
        if prof.engine != "rvc":
            return True, ""
        try:
            paths = self.rvc_paths(prof)
        except VoxShiftError as exc:
            return False, exc.message
        missing = [str(p) for p in (paths.synthesizer, paths.hubert_dir / "pytorch_model.bin") if not Path(p).is_file()]
        if missing:
            return False, "modèles non téléchargés"
        return True, ""

    def rvc_paths(self, prof: VoiceProfile) -> RVCModelPaths:
        cfg = self.config_provider()
        mm = self.models
        hub_rel = "base/hubert_base/pytorch_model.bin"
        rmvpe_rel = "base/rmvpe.pt"
        model_id = prof.model or "rvc-base"
        if model_id == "rvc-base":
            # « rvc-base » = générateur pré-entraîné choisi dans les paramètres (32/40/48 kHz)
            model_id = cfg.engine.rvc_model if cfg.engine.rvc_model in mm.entries else "rvc-base-40k"
        if model_id in mm.entries:
            rel = mm.entries[model_id].files[0].path
            synth, synth_sha, index = mm.file_path(rel), mm.sha_for(rel), None
        else:
            if prof.directory is None:
                raise VoxShiftError(f"Modèle introuvable pour la voix {prof.id} : {model_id}")
            synth = (prof.directory / str(model_id)).resolve()
            if prof.directory.resolve() not in synth.parents:
                raise VoxShiftError("Chemin de modèle hors du dossier de la voix (refusé)")
            synth_sha = prof.params.get("model_sha256")
            idx = prof.params.get("index_file")
            index = (prof.directory / idx) if idx else None
        return RVCModelPaths(
            synthesizer=synth,
            hubert_dir=mm.file_path(hub_rel).parent,
            rmvpe=mm.file_path(rmvpe_rel),
            index=index,
            synthesizer_sha256=synth_sha,
            hubert_sha256=mm.sha_for(hub_rel),
            rmvpe_sha256=mm.sha_for(rmvpe_rel),
        )

    # ------------------------------------------------------------ spécifications
    def _global_params(self, engine: str) -> dict[str, Any]:
        cfg = self.config_provider()
        g: dict[str, Any] = {"user_f0_hz": cfg.calibration.user_f0_hz}
        if engine == "rvc":
            g.update(
                f0_method=cfg.engine.f0_method,
                rms_mix_rate=cfg.engine.rms_mix_rate,
                silence_threshold_db=cfg.engine.silence_threshold_db,
            )
        return g

    def engine_spec(self, prof: VoiceProfile, override_engine: str | None = None) -> EngineSpec:
        """Construit la spécification moteur d'un profil (vérifie le consentement)."""
        prof.check_consent()
        if prof.engine == "openvoice":
            raise VoxShiftError(
                f"« {prof.name} » est une voix clonée : sur cet ordinateur elle sert uniquement à convertir des enregistrements.",
                hint="Mesuré : OpenVoice est 1 à 1,5 fois trop lent pour un appel en direct sans GPU. Utilisez « Convertir… ».",
            )
        cfg = self.config_provider()
        engine = override_engine or prof.engine
        if cfg.engine.mode == "remote" and engine == "rvc":
            engine = "remote"
        params = self._global_params(engine if engine != "remote" else "rvc")
        params.update(prof.params)
        context = self._context(engine, prof)
        if engine == "remote":
            context["remote"] = cfg.remote
            context["privacy"] = cfg.privacy
            context["profile_payload"] = {"profile_id": prof.id, "params": params}
        fallback = None
        if prof.fallback:
            fb_engine = prof.fallback.get("engine", "dsp")
            fb_params = self._global_params(fb_engine)
            fb_params.update(prof.fallback.get("params") or {})
            fb_label = "repli IA temps réel" if fb_engine == "llvc" else "repli DSP"
            fb_fallback = None
            if fb_engine != "dsp":  # dernier recours : DSP
                fb_fallback = EngineSpec(
                    "dsp",
                    {**self._global_params("dsp"), **(prof.fallback.get("dsp_params") or {})},
                    {},
                    prof.id,
                    f"{prof.name} (repli DSP)",
                )
            fallback = EngineSpec(
                fb_engine,
                fb_params,
                self._context(fb_engine, prof),
                prof.id,
                f"{prof.name} ({fb_label})",
                None,
                fb_fallback,
            )
        block = cfg.engine.block_ms or prof.block_ms
        return EngineSpec(engine, params, context, prof.id, prof.name, block, fallback)

    def _context(self, engine: str, prof: VoiceProfile) -> dict[str, Any]:
        cfg = self.config_provider()
        context: dict[str, Any] = {"torch_threads": cfg.engine.torch_threads}
        if engine == "rvc":
            context["rvc_paths"] = self.rvc_paths(prof)
        elif engine in ("llvc", "anon-ia"):
            rel = self.models.entries["llvc"].files[0].path
            context["llvc_checkpoint"] = self.models.file_path(rel)
            context["llvc_sha256"] = self.models.sha_for(rel)
        return context

    # --------------------------------------------------------------- import
    def import_rvc_model(
        self,
        name: str,
        category: str,
        description: str,
        pth_file: Path,
        consent: Consent | None,
        identity: str,
        index_file: Path | None = None,
        params: dict[str, Any] | None = None,
    ) -> VoiceProfile:
        """Importe un modèle RVC (.pth) entraîné ailleurs.

        Pour une voix de personne réelle (``identity='real-person'``), une fiche
        de consentement valide est obligatoire ; elle est enregistrée avec la voix.
        """
        from voxshift.voice_engine.engines.rvc.synthesizer import load_synthesizer
        from voxshift.voice_engine.model_loader import sha256_file

        if identity not in IDENTITIES:
            raise VoxShiftError(f"Type d'identité invalide : {identity}")
        if identity == "real-person":
            if consent is None:
                raise ConsentRequiredError("Le consentement de la personne est obligatoire pour importer sa voix.")
            consent.validate()
        pth_file = Path(pth_file)
        if pth_file.suffix.lower() not in (".pth", ".pt"):
            raise VoxShiftError("Format attendu : fichier .pth (modèle RVC exporté)")
        loaded = load_synthesizer(pth_file)  # validation sûre (weights_only) avant copie
        if not loaded.if_f0:
            raise VoxShiftError("Ce modèle RVC n'utilise pas la hauteur (f0) : non pris en charge en temps réel.")
        base_id = re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")[:40] or "voix"
        vid, i = base_id, 2
        while vid in self.profiles or (self.user_dir / vid).exists():
            vid, i = f"{base_id}-{i}", i + 1
        dest = self.user_dir / vid
        dest.mkdir(parents=True)
        shutil.copy2(pth_file, dest / "model.pth")
        p = dict(params or {})
        p.setdefault("pitch_mode", "relative")
        p.setdefault("semitones", 0.0)
        p["model_sha256"] = sha256_file(dest / "model.pth")
        if index_file:
            shutil.copy2(index_file, dest / "model.index")
            p["index_file"] = "model.index"
            p.setdefault("index_rate", 0.5)
        if consent and consent.evidence_file:
            ev = Path(consent.evidence_file)
            if ev.is_file():
                shutil.copy2(ev, dest / f"consentement{ev.suffix}")
                consent.evidence_file = f"consentement{ev.suffix}"
        prof = VoiceProfile(
            id=vid,
            name=name,
            category=category or "Naturel personnalisé",
            description=description,
            engine="rvc",
            model="model.pth",
            params=p,
            fallback={
                "engine": "dsp",
                "params": {"pitch_mode": p.get("pitch_mode"), "semitones": p.get("semitones", 0.0)},
            },
            identity=identity,
            consent=consent,
            license="Modèle fourni par l'utilisateur",
            builtin=False,
            directory=dest,
        )
        (dest / "profile.yaml").write_text(
            yaml.safe_dump(prof.to_yaml_dict(), allow_unicode=True, sort_keys=False), encoding="utf-8"
        )
        log.info("Voix importée : %s (%s, %d Hz)", vid, loaded.version, loaded.tgt_sr)
        self._audit("voix_importee", vid, identity, consent)
        self.reload()
        return self.get(vid)

    def save_custom_profile(self, base: VoiceProfile, name: str, params: dict[str, Any]) -> VoiceProfile:
        """Enregistre un réglage personnalisé (Studio) comme nouvelle voix."""
        base_id = re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")[:40] or "perso"
        vid, i = base_id, 2
        while vid in self.profiles or (self.user_dir / vid).exists():
            vid, i = f"{base_id}-{i}", i + 1
        dest = self.user_dir / vid
        dest.mkdir(parents=True)
        merged = dict(base.params)
        merged.update(params)
        prof = VoiceProfile(
            id=vid,
            name=name,
            category="Naturel personnalisé",
            description=f"Réglage personnalisé dérivé de « {base.name} »",
            engine=base.engine,
            model=base.model if base.builtin else None,
            params=merged,
            fallback=base.fallback,
            identity=base.identity,
            consent=base.consent,
            license=base.license,
            builtin=False,
            directory=dest,
        )
        if not base.builtin and base.directory and base.model:
            shutil.copy2(base.directory / base.model, dest / base.model)
            prof.model = base.model
        elif base.builtin:
            prof.model = base.model
        (dest / "profile.yaml").write_text(
            yaml.safe_dump(prof.to_yaml_dict(), allow_unicode=True, sort_keys=False), encoding="utf-8"
        )
        self.reload()
        return self.get(vid)

    def _audit(self, event: str, voice_id: str, identity: str, consent) -> None:
        if self.audit is not None and self.config_provider().privacy.audit_log:
            c = consent
            self.audit.record(
                event,
                voix=voice_id,
                identite=identity,
                consentement={
                    "personne": c.subject_name,
                    "date": c.granted_on,
                    "usage": c.scope,
                    "declare_par": c.declared_by,
                }
                if c
                else None,
            )

    def delete_user_voice(self, profile_id: str) -> None:
        prof = self.get(profile_id)
        self._audit("voix_supprimee", profile_id, prof.identity, None)
        if prof.builtin or prof.directory is None:
            raise VoxShiftError("Les voix intégrées ne peuvent pas être supprimées")
        shutil.rmtree(prof.directory)
        self.reload()

    # ------------------------------------------------------------ préécoute
    def render_preview(
        self, prof: VoiceProfile, audio: np.ndarray, converter_factory, sample_rate: int = 48000
    ) -> np.ndarray:
        """Rend hors-ligne un extrait avec le moteur du profil (même code que le temps réel)."""
        spec = self.engine_spec(prof)
        engine = converter_factory(spec)
        try:
            from voxshift.voice_engine.base import render_offline

            out = render_offline(engine, audio)
            peak = float(np.max(np.abs(out))) if out.size else 0.0
            if peak > 0.98:
                out = out * (0.98 / peak)
            return out.astype(np.float32)
        finally:
            engine.close()

    # ------------------------------------------------------------- clonage
    def _cloner(self: VoiceService):
        from voxshift.voice_engine.engines.openvoice.cloner import VoiceCloner

        entry = self.models.entries["openvoice-v2"]
        ckpt = next(f for f in entry.files if f.path.endswith("checkpoint.pth"))
        return VoiceCloner.shared(self.models.file_path(ckpt.path).parent, ckpt.sha256)

    def create_cloned_voice(
        self: VoiceService,
        name: str,
        reference: np.ndarray,
        sample_rate: int,
        consent: Consent | None,
        identity: str = "real-person",
        description: str = "",
    ) -> VoiceProfile:
        """Crée une voix clonée à partir d'un extrait de référence.

        Confidentialité : l'extrait n'est jamais écrit sur disque ; seule l'empreinte
        vocale (256 nombres) est enregistrée, avec la fiche de consentement.
        """
        import torch

        from voxshift.voice_engine.model_loader import sha256_file

        if identity not in ("real-person", "self"):
            raise VoxShiftError(
                "Le clonage concerne une voix réelle : « real-person » (autre personne) ou « self » (vous)."
            )
        if identity == "real-person":
            if consent is None:
                raise ConsentRequiredError(
                    "Le consentement explicite de la personne est obligatoire pour cloner sa voix."
                )
            consent.validate()
        se = self._cloner().embedding(reference, sample_rate)
        vid = _new_voice_id(name, self.profiles, self.user_dir)
        dest = self.user_dir / vid
        dest.mkdir(parents=True)
        torch.save(se.cpu(), dest / "embedding.pt")
        if consent and consent.evidence_file:
            ev = Path(consent.evidence_file)
            if ev.is_file():
                shutil.copy2(ev, dest / f"consentement{ev.suffix}")
                consent.evidence_file = f"consentement{ev.suffix}"
        prof = VoiceProfile(
            id=vid,
            name=name,
            category="Naturel personnalisé",
            description=description
            or "Voix clonée sans entraînement (OpenVoice V2) — conversion de fichiers et messages.",
            engine="openvoice",
            model="embedding.pt",
            params={
                "tau": 0.3,
                "embedding_sha256": sha256_file(dest / "embedding.pt"),
                "reference_seconds": round(len(reference) / sample_rate, 1),
            },
            identity=identity,
            consent=consent,
            license="Empreinte créée localement (OpenVoice V2, MIT)",
            builtin=False,
            directory=dest,
            tags=["fichiers-seulement"],
        )
        (dest / "profile.yaml").write_text(
            yaml.safe_dump(prof.to_yaml_dict(), allow_unicode=True, sort_keys=False), encoding="utf-8"
        )
        self._audit("voix_clonee", vid, identity, consent)
        log.info(
            "Voix clonée créée : %s (%.0f s de référence, extrait non conservé)", vid, len(reference) / sample_rate
        )
        self.reload()
        return self.get(vid)

    def clone_convert(
        self: VoiceService, prof: VoiceProfile, audio: np.ndarray, sample_rate: int, progress=None
    ) -> np.ndarray:
        from voxshift.voice_engine.model_loader import safe_torch_load

        prof.check_consent()
        if prof.engine != "openvoice" or prof.directory is None:
            raise VoxShiftError("Cette voix n'est pas une voix clonée.")
        se = safe_torch_load(prof.directory / str(prof.model), prof.params.get("embedding_sha256"))
        return self._cloner().convert(audio, sample_rate, se, tau=float(prof.params.get("tau", 0.3)), progress=progress)
