"""Configuration typée de VoxShift.

Chargement : ``config/default.yaml`` (fourni) fusionné avec ``config/user.yaml``
(réglages de l'utilisateur). Les valeurs sont validées (types et bornes) ; une
valeur invalide est remplacée par la valeur par défaut avec un avertissement,
pour qu'un fichier abîmé n'empêche jamais l'application de démarrer.
"""

from __future__ import annotations

import copy
import dataclasses
import logging
import threading
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import yaml

from voxshift.core.exceptions import ConfigurationError

log = logging.getLogger(__name__)


@dataclass
class AudioConfig:
    input_device: str | None = None
    monitor_device: str | None = None
    sample_rate: int = 48000
    fragment_ms: int = 10
    input_gain_db: float = 0.0
    output_gain_db: float = 0.0
    monitor_gain_db: float = -6.0
    highpass_hz: float = 70.0
    noise_gate_db: float = -55.0
    denoise_strength: float = 0.5
    safety_ms: int = 60
    reconnect: bool = True


@dataclass
class VirtualMicConfig:
    sink_name: str = "voxshift_sink"
    source_name: str = "voxshift_mic"
    description: str = "VoxShift Microphone"
    channels: int = 1
    create_on_start: bool = True
    remove_on_exit: bool = True
    set_as_default: bool = False


@dataclass
class EngineConfig:
    mode: str = "local"
    default_profile: str = "naturel-feminin"
    block_ms: int | None = None
    crossfade_ms: int = 50
    extra_context_ms: int = 1000
    torch_threads: int = 0
    f0_method: str = "rmvpe"
    rms_mix_rate: float = 0.25
    silence_threshold_db: float = -50.0
    auto_fallback: bool = True
    rvc_model: str = "rvc-base-40k"


@dataclass
class RemoteConfig:
    host: str = "127.0.0.1"
    port: int = 8765
    token: str = ""
    use_tls: bool = False
    ca_file: str = ""
    timeout_ms: int = 1500


@dataclass
class PrivacyConfig:
    allow_remote_audio: bool = False
    show_activation_warning: bool = True
    watermark_exports: bool = True
    audit_log: bool = True


@dataclass
class CalibrationConfig:
    user_f0_hz: float | None = None


@dataclass
class UIConfig:
    theme: str = "dark"
    start_minimized: bool = False


@dataclass
class LoggingConfig:
    level: str = "INFO"


@dataclass
class VoxShiftConfig:
    audio: AudioConfig = field(default_factory=AudioConfig)
    virtual_mic: VirtualMicConfig = field(default_factory=VirtualMicConfig)
    engine: EngineConfig = field(default_factory=EngineConfig)
    remote: RemoteConfig = field(default_factory=RemoteConfig)
    privacy: PrivacyConfig = field(default_factory=PrivacyConfig)
    calibration: CalibrationConfig = field(default_factory=CalibrationConfig)
    ui: UIConfig = field(default_factory=UIConfig)
    logging: LoggingConfig = field(default_factory=LoggingConfig)

    def to_dict(self) -> dict[str, Any]:
        return dataclasses.asdict(self)


# Bornes de validation : (min, max) ou ensemble de valeurs permises
CONSTRAINTS: dict[str, Any] = {
    "audio.sample_rate": {16000, 22050, 24000, 32000, 44100, 48000},
    "audio.fragment_ms": (5, 50),
    "audio.input_gain_db": (-30.0, 30.0),
    "audio.output_gain_db": (-30.0, 30.0),
    "audio.monitor_gain_db": (-60.0, 12.0),
    "audio.highpass_hz": (0.0, 400.0),
    "audio.noise_gate_db": (-100.0, -10.0),
    "audio.denoise_strength": (0.0, 1.0),
    "audio.safety_ms": (0, 1000),
    "virtual_mic.channels": {1, 2},
    "engine.mode": {"local", "remote"},
    "engine.block_ms": (20, 2000),
    "engine.crossfade_ms": (10, 200),
    "engine.extra_context_ms": (0, 5000),
    "engine.torch_threads": (0, 256),
    "engine.f0_method": {"rmvpe", "yin"},
    "engine.rms_mix_rate": (0.0, 1.0),
    "engine.silence_threshold_db": (-100.0, 0.0),
    "remote.port": (1, 65535),
    "remote.timeout_ms": (100, 30000),
    "calibration.user_f0_hz": (40.0, 600.0),
    "ui.theme": {"dark", "light"},
    "logging.level": {"DEBUG", "INFO", "WARNING", "ERROR"},
}


def _coerce(value: Any, default: Any, typ: Any, key: str) -> Any:
    if value is None:
        return None if (default is None or "None" in str(typ)) else default
    target = type(default) if default is not None else None
    if target is None:
        if "int" in str(typ) and "float" not in str(typ):
            target = int
        elif "float" in str(typ):
            target = float
        elif "str" in str(typ):
            target = str
    try:
        if target is bool:
            if isinstance(value, str):
                return value.strip().lower() in ("1", "true", "oui", "yes", "on")
            return bool(value)
        if target in (int, float, str):
            return target(value)
    except (TypeError, ValueError):
        log.warning("Valeur invalide pour %s : %r (défaut conservé)", key, value)
        return default
    return value


def _validate(key: str, value: Any, default: Any) -> Any:
    rule = CONSTRAINTS.get(key)
    if rule is None or value is None:
        return value
    if isinstance(rule, set):
        if value not in rule:
            log.warning("Valeur hors liste pour %s : %r (défaut %r)", key, value, default)
            return default
    else:
        lo, hi = rule
        if not (lo <= value <= hi):
            log.warning("Valeur hors bornes pour %s : %r (∈ [%s, %s])", key, value, lo, hi)
            return default
    return value


def _apply(section_obj: Any, data: dict[str, Any], prefix: str) -> None:
    fields = {f.name: f for f in dataclasses.fields(section_obj)}
    for k, v in (data or {}).items():
        if k not in fields:
            log.warning("Clé de configuration inconnue ignorée : %s.%s", prefix, k)
            continue
        default = getattr(section_obj, k)
        key = f"{prefix}.{k}"
        v = _coerce(v, default, fields[k].type, key)
        setattr(section_obj, k, _validate(key, v, default))


def config_from_dict(data: dict[str, Any]) -> VoxShiftConfig:
    cfg = VoxShiftConfig()
    for section in dataclasses.fields(cfg):
        if section.name in (data or {}):
            _apply(getattr(cfg, section.name), data[section.name], section.name)
    for k in data or {}:
        if k not in {f.name for f in dataclasses.fields(cfg)}:
            log.warning("Section de configuration inconnue ignorée : %s", k)
    return cfg


def _deep_merge(base: dict, over: dict) -> dict:
    out = copy.deepcopy(base)
    for k, v in (over or {}).items():
        if isinstance(v, dict) and isinstance(out.get(k), dict):
            out[k] = _deep_merge(out[k], v)
        else:
            out[k] = v
    return out


def _read_yaml(path: Path) -> dict:
    if not path.is_file():
        return {}
    try:
        data = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    except yaml.YAMLError as exc:
        raise ConfigurationError(f"Fichier de configuration illisible : {path}", hint=str(exc)) from exc
    if not isinstance(data, dict):
        raise ConfigurationError(f"Fichier de configuration invalide (dictionnaire attendu) : {path}")
    return data


class ConfigStore:
    """Charge, valide et enregistre la configuration (thread-safe)."""

    def __init__(self, default_path: Path, user_path: Path):
        self.default_path = Path(default_path)
        self.user_path = Path(user_path)
        self._lock = threading.RLock()
        self.config = self.load()

    def load(self) -> VoxShiftConfig:
        with self._lock:
            base = _read_yaml(self.default_path)
            try:
                user = _read_yaml(self.user_path)
            except ConfigurationError as exc:
                log.error("%s — réglages utilisateur ignorés", exc.message)
                user = {}
            self.config = config_from_dict(_deep_merge(base, user))
            return self.config

    def save(self) -> None:
        """Écrit uniquement les valeurs qui diffèrent des valeurs par défaut."""
        with self._lock:
            defaults = config_from_dict(_read_yaml(self.default_path)).to_dict()
            current = self.config.to_dict()
            diff: dict[str, dict] = {}
            for sec, vals in current.items():
                for k, v in vals.items():
                    if defaults.get(sec, {}).get(k) != v:
                        diff.setdefault(sec, {})[k] = v
            self.user_path.parent.mkdir(parents=True, exist_ok=True)
            tmp = self.user_path.with_suffix(".tmp")
            tmp.write_text(
                "# Réglages VoxShift de l'utilisateur (écrit automatiquement)\n"
                + yaml.safe_dump(diff, allow_unicode=True, sort_keys=True),
                encoding="utf-8",
            )
            tmp.replace(self.user_path)

    def update(self, section: str, **values: Any) -> VoxShiftConfig:
        with self._lock:
            obj = getattr(self.config, section)
            _apply(obj, values, section)
            self.save()
            return self.config
