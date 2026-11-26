"""Racine de composition : assemble services, moteur et pipeline.

Utilisée à l'identique par l'interface graphique et la CLI.
"""

from __future__ import annotations

import contextlib
import logging
import os
import threading
from pathlib import Path

import numpy as np

from voxshift.app.config import ConfigStore, VoxShiftConfig
from voxshift.audio.audio_pipeline import AudioPipeline, PipelineOptions
from voxshift.core.events import EventBus, EventType
from voxshift.core.exceptions import PrivacyError, VoxShiftError
from voxshift.core.paths import Paths, get_paths
from voxshift.services.device_service import DeviceService
from voxshift.services.performance_service import PerformanceMonitor
from voxshift.services.voice_service import VoiceProfile, VoiceService
from voxshift.voice_engine.converter import EngineSpec, VoiceConverter
from voxshift.voice_engine.model_manager import ModelManager
from voxshift.voice_engine.registry import build_default_registry

log = logging.getLogger(__name__)


class VoxShiftApplication:
    def __init__(self, paths: Paths | None = None):
        self.paths = (paths or get_paths()).ensure()
        self.bus = EventBus()
        self.store = ConfigStore(self.paths.default_config, self.paths.user_config)
        self.registry = build_default_registry()
        self.registry.load_entry_points()
        self.registry.load_plugins_dir(self.paths.plugins_dir)
        self.models = ModelManager(self.paths.models_manifest, self.paths.models_dir)
        self.devices = DeviceService(self.paths, self.bus, self.config_provider)
        self.voices = VoiceService(
            self.paths.builtin_voices_dir, self.paths.user_voices_dir, self.models, self.bus, self.config_provider
        )
        cfg = self.config
        self.converter = VoiceConverter(
            self.registry,
            self.bus,
            cfg.audio.sample_rate,
            cfg.engine.crossfade_ms,
            cfg.engine.extra_context_ms,
            cfg.engine.auto_fallback,
        )
        self.pipeline = AudioPipeline(self.converter, self.bus, self.pipeline_options())
        self.perf = PerformanceMonitor()
        from voxshift.services.audit_service import AuditLog

        self.audit = AuditLog(self.paths.root / "audit" / "audit.jsonl")
        self._watermarker = None
        self.voices.audit = self.audit
        self._subscribe_audit()
        self.current_profile: VoiceProfile | None = None
        self._torch_configured = False
        self._lock = threading.RLock()
        self._write_pid()

    # --------------------------------------------------------------- config
    @property
    def config(self) -> VoxShiftConfig:
        return self.store.config

    def config_provider(self) -> VoxShiftConfig:
        return self.store.config

    def update_config(self, section: str, **values) -> None:
        self.store.update(section, **values)
        self.bus.publish(EventType.CONFIG_CHANGED, section=section, values=values)
        if section == "audio":
            self.pipeline.set_options(**{k: v for k, v in values.items() if hasattr(self.pipeline.opt, k)})
        if section == "engine":
            self.converter.auto_fallback = self.config.engine.auto_fallback

    def pipeline_options(self) -> PipelineOptions:
        a = self.config.audio
        return PipelineOptions(
            sample_rate=a.sample_rate,
            fragment=a.sample_rate * a.fragment_ms // 1000,
            input_gain_db=a.input_gain_db,
            output_gain_db=a.output_gain_db,
            monitor_gain_db=a.monitor_gain_db,
            highpass_hz=a.highpass_hz,
            noise_gate_db=a.noise_gate_db,
            denoise_strength=a.denoise_strength,
            safety_ms=a.safety_ms,
            reconnect=a.reconnect,
        )

    # ------------------------------------------------------- audit & tatouage
    def _subscribe_audit(self) -> None:
        def on(ev):
            if not self.config.privacy.audit_log:
                return
            prof = self.current_profile
            if ev.type == EventType.PIPELINE_STARTED:
                self.audit.record(
                    "transformation_demarree",
                    voix=prof.id if prof else None,
                    anonymisation=bool(prof and prof.category == "Anonymisation"),
                    mode_appel=bool(getattr(self, "call_mode", False)),
                )
            elif ev.type == EventType.PIPELINE_STOPPED:
                self.audit.record("transformation_arretee")
            elif ev.type == EventType.VOICE_SELECTED:
                self.audit.record("voix_selectionnee", voix=ev.get("profile"), moteur=ev.get("engine"))
            elif ev.type == EventType.ENGINE_FALLBACK:
                self.audit.record("repli_moteur", moteur=ev.get("engine"), raison=ev.get("reason"))

        self.bus.subscribe("*", on)

    def watermarker(self):
        if self._watermarker is None:
            from voxshift.voice_engine.watermark import Watermarker

            self.ensure_torch()
            mm = self.models
            files = {f.path.rsplit("/", 1)[-1]: f for f in mm.entries["audioseal"].files}
            self._watermarker = Watermarker(
                mm.file_path(files["generator_base.pth"].path).parent,
                files["generator_base.pth"].sha256,
                files["detector_base.pth"].sha256,
            )
        return self._watermarker

    def finalize_export(self, audio: np.ndarray, purpose: str) -> np.ndarray:
        """Applique le tatouage (si activé et disponible) à un audio produit par VoxShift."""
        marked = False
        if self.config.privacy.watermark_exports and self.models.is_installed("audioseal"):
            try:
                audio = self.watermarker().embed(audio, self.config.audio.sample_rate)
                marked = True
            except Exception:
                log.exception("Tatouage impossible : export sans marque")
        if self.config.privacy.audit_log:
            self.audit.record(
                "export_audio",
                usage=purpose,
                duree_s=round(len(audio) / self.config.audio.sample_rate, 1),
                tatouage=marked,
                voix=self.current_profile.id if self.current_profile else None,
            )
        return audio

    # ---------------------------------------------------------------- voix
    def ensure_torch(self) -> None:
        if not self._torch_configured:
            try:
                from voxshift.voice_engine.inference import configure_torch

                configure_torch(self.config.engine.torch_threads)
            except Exception:
                log.warning("PyTorch indisponible : seuls les moteurs non-IA fonctionneront")
            self._torch_configured = True

    def select_voice(self, profile_id: str, blocking: bool = False, on_done=None) -> VoiceProfile:
        prof = self.voices.get(profile_id)
        spec = self.voices.engine_spec(prof)  # lève ConsentRequiredError si besoin
        if spec.engine == "remote" and not self.config.privacy.allow_remote_audio:
            raise PrivacyError(
                "L'envoi de votre voix vers un serveur distant n'est pas autorisé.",
                hint="Paramètres > Confidentialité : autorisez explicitement le mode distant.",
            )
        if spec.engine in ("rvc", "llvc"):
            self.ensure_torch()
        self.current_profile = prof
        self.converter.load(spec, on_done=on_done, blocking=blocking)
        self.bus.publish(EventType.VOICE_SELECTED, profile=prof.id, name=prof.name, engine=spec.engine)
        return prof

    def build_engine(self, spec: EngineSpec):
        if spec.engine in ("rvc", "llvc"):
            self.ensure_torch()
        return self.converter.build(spec)

    def preview(self, profile_id: str, audio: np.ndarray) -> np.ndarray:
        prof = self.voices.get(profile_id)
        if prof.engine == "openvoice":
            self.ensure_torch()
            return self.voices.clone_convert(prof, audio, self.config.audio.sample_rate)
        return self.voices.render_preview(prof, audio, self.build_engine, self.config.audio.sample_rate)

    # ------------------------------------------------------------ traitement
    def start_processing(self, monitor: bool = False, create_vmic: bool | None = None, call_mode: bool = False) -> None:
        """Démarre micro → moteur → micro virtuel (et écoute de contrôle en option).

        ``call_mode`` : « Mode appel » — le micro virtuel devient aussi le micro par défaut du système
        (Chrome l'utilise sans réglage) ; le micro d'origine est restauré à l'arrêt.
        """
        with self._lock:
            cfg = self.config
            want_vmic = cfg.virtual_mic.create_on_start if create_vmic is None else create_vmic
            if want_vmic or call_mode:
                want_vmic = True
                st = self.devices.vmic.create(make_default=call_mode or cfg.virtual_mic.set_as_default)
                self.call_mode = call_mode
                self.bus.publish(EventType.VMIC_CHANGED, exists=st.exists, is_default=st.is_default)
            if self.current_profile is None and self.converter.spec is None:
                try:
                    self.select_voice(cfg.engine.default_profile, blocking=True)
                except VoxShiftError as exc:
                    log.warning("Voix par défaut indisponible : %s", exc.message)
            self.pipeline.opt = self.pipeline_options()
            self.pipeline.start(
                self.devices.capture_factory(),
                self.devices.vmic_sink_factory() if want_vmic else None,
                self.devices.monitor_sink_factory() if monitor else None,
            )
            self.perf.start()
            self._start_routing_guard()

    def _start_routing_guard(self) -> None:
        def loop():
            while self.pipeline.running and not self._guard_stop.wait(2.0):
                self.devices.enforce_capture_routing()

        self._guard_stop = threading.Event()
        threading.Thread(target=loop, name="routing-guard", daemon=True).start()

    def stop_processing(self) -> None:
        with self._lock:
            if hasattr(self, "_guard_stop"):
                self._guard_stop.set()
            self.pipeline.stop()
            if getattr(self, "call_mode", False):
                try:
                    self.devices.vmic.unset_default()  # rend son micro habituel au système
                except Exception:
                    log.exception("Restauration du micro par défaut")
                self.call_mode = False
                self.bus.publish(EventType.VMIC_CHANGED, exists=True, is_default=False)

    def set_monitor(self, enabled: bool, source: str = "processed") -> None:
        self.pipeline.set_monitor(self.devices.monitor_sink_factory() if enabled else None, source)

    def shutdown(self) -> None:
        """Arrêt propre : flux, surveillance, micro virtuel (selon la configuration)."""
        log.info("Arrêt de VoxShift")
        try:
            self.pipeline.stop()
        except Exception:
            log.exception("Arrêt du pipeline")
        self.perf.stop()
        self.devices.stop_watching()
        if self.config.virtual_mic.remove_on_exit:
            try:
                self.devices.remove_vmic()
            except Exception:
                log.exception("Suppression du micro virtuel")
        self.converter.close()
        self._remove_pid()

    # ------------------------------------------------------------------ pid
    @property
    def pid_file(self) -> Path:
        return self.paths.run_dir / "voxshift.pid"

    def _write_pid(self) -> None:
        with contextlib.suppress(OSError):
            self.pid_file.write_text(str(os.getpid()))

    def _remove_pid(self) -> None:
        try:
            if self.pid_file.read_text().strip() == str(os.getpid()):
                self.pid_file.unlink()
        except OSError:
            pass
