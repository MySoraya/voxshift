"""Façade de conversion : moteur courant, changement de voix à chaud, repli.

* Le nouveau moteur est chargé et « amorcé » dans un thread séparé pendant
  que l'ancien continue de traiter le flux ; l'échange est atomique, sans
  redémarrage du pipeline.
* Si le moteur lève une exception, ou ne tient plus le temps réel pendant
  plusieurs secondes, le convertisseur bascule sur un moteur de repli et
  publie un évènement explicite (l'interface l'affiche : rien n'est masqué).
"""

from __future__ import annotations

import collections
import logging
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

import numpy as np

from voxshift.core.events import EventBus, EventType
from voxshift.core.exceptions import VoxShiftError
from voxshift.voice_engine.base import StreamSettings, VoiceEngine
from voxshift.voice_engine.engines.dsp import PassthroughEngine
from voxshift.voice_engine.registry import EngineRegistry

log = logging.getLogger(__name__)


@dataclass
class EngineSpec:
    """Ce qu'il faut pour construire un moteur (produit par VoiceService)."""

    engine: str
    params: dict[str, Any]
    context: dict[str, Any]
    profile_id: str = ""
    profile_name: str = ""
    block_ms: int | None = None
    fallback: EngineSpec | None = None


class VoiceConverter:
    def __init__(
        self,
        registry: EngineRegistry,
        bus: EventBus,
        sample_rate: int = 48000,
        crossfade_ms: int = 50,
        extra_context_ms: int = 1000,
        auto_fallback: bool = True,
        overload_seconds: float = 4.0,
    ):
        self.registry = registry
        self.bus = bus
        self.sample_rate = sample_rate
        self.crossfade_ms = crossfade_ms
        self.extra_context_ms = extra_context_ms
        self.auto_fallback = auto_fallback
        self.overload_seconds = overload_seconds
        self._lock = threading.RLock()
        self._engine: VoiceEngine = PassthroughEngine(StreamSettings(sample_rate, 20))
        self._spec: EngineSpec | None = None
        self._loading: threading.Thread | None = None
        self._load_token = 0
        self.proc_times: collections.deque[float] = collections.deque(maxlen=400)
        self._overload_since: float | None = None
        self.fallback_reason = ""
        self.last_error = ""

    # ------------------------------------------------------------ accesseurs
    @property
    def engine(self) -> VoiceEngine:
        return self._engine

    @property
    def spec(self) -> EngineSpec | None:
        return self._spec

    @property
    def block_frames(self) -> int:
        return self._engine.block_frames

    @property
    def loading(self) -> bool:
        return bool(self._loading and self._loading.is_alive())

    def settings_for(self, spec: EngineSpec) -> StreamSettings:
        info = self.registry.get(spec.engine)
        block = spec.block_ms or (info.default_block_ms if info else 250)
        return StreamSettings(self.sample_rate, block, self.crossfade_ms, self.extra_context_ms)

    # --------------------------------------------------------------- moteurs
    def build(self, spec: EngineSpec) -> VoiceEngine:
        info = self.registry.get(spec.engine)
        if info is None:
            raise VoxShiftError(f"Moteur inconnu : {spec.engine}")
        av = info.availability()
        if not av.available:
            raise VoxShiftError(f"Moteur {info.display_name} indisponible : {av.reason}")
        eng = info.factory(self.settings_for(spec), dict(spec.params), dict(spec.context))
        eng.warmup()
        return eng

    def load(
        self, spec: EngineSpec, on_done: Callable[[bool, str], None] | None = None, blocking: bool = False
    ) -> None:
        """Charge un moteur (en arrière-plan par défaut) puis l'active."""
        with self._lock:
            self._load_token += 1
            token = self._load_token
        self.bus.publish(EventType.ENGINE_LOADING, profile=spec.profile_id, engine=spec.engine)

        def work():
            t0 = time.perf_counter()
            try:
                eng = self.build(spec)
            except Exception as exc:
                msg = exc.user_message() if isinstance(exc, VoxShiftError) else str(exc)
                log.exception("Chargement du moteur %s impossible", spec.engine)
                self.last_error = msg
                self.bus.publish(EventType.ENGINE_ERROR, profile=spec.profile_id, engine=spec.engine, message=msg)
                if spec.fallback is not None and self.auto_fallback:
                    self._activate_fallback(spec, f"{spec.engine} indisponible : {msg}")
                if on_done:
                    on_done(False, msg)
                return
            with self._lock:
                if token != self._load_token:  # une sélection plus récente a eu lieu
                    eng.close()
                    return
                old = self._engine
                self._engine = eng
                self._spec = spec
                self.proc_times.clear()
                self._overload_since = None
                self.fallback_reason = ""
            if old is not eng:
                old.close()
            dt = time.perf_counter() - t0
            log.info("Moteur actif : %s (%s) chargé en %.1f s", eng.display_name, spec.profile_name, dt)
            self.bus.publish(
                EventType.ENGINE_READY,
                profile=spec.profile_id,
                engine=spec.engine,
                is_ai=eng.is_ai,
                display_name=eng.display_name,
                load_s=dt,
                latency_s=eng.algorithmic_latency_s,
            )
            if on_done:
                on_done(True, "")

        if blocking:
            work()
        else:
            self._loading = threading.Thread(target=work, name="engine-load", daemon=True)
            self._loading.start()

    def update_params(self, params: dict[str, Any]) -> None:
        with self._lock:
            self._engine.update_params(params)
            if self._spec:
                self._spec.params.update(params)

    def _activate_fallback(self, spec: EngineSpec, reason: str) -> None:
        fb = spec.fallback
        if fb is None:
            return
        eng = None
        while fb is not None and eng is None:
            try:
                eng = self.build(fb)
            except Exception:
                log.exception("Le moteur de repli %s a échoué", fb.engine)
                fb = fb.fallback
        if eng is None:
            log.error("Aucun moteur de repli disponible : voix originale")
            eng = PassthroughEngine(StreamSettings(self.sample_rate, 20))
            fb = EngineSpec("passthrough", {}, {}, spec.profile_id, "Voix originale")
        with self._lock:
            old, self._engine = self._engine, eng
            self._spec = fb
            self.fallback_reason = reason
            self.proc_times.clear()
        if old is not eng:
            old.close()
        log.warning("Repli activé (%s) : %s", eng.display_name, reason)
        self.bus.publish(
            EventType.ENGINE_FALLBACK, engine=eng.name, display_name=eng.display_name, is_ai=eng.is_ai, reason=reason
        )

    # ------------------------------------------------------------ traitement
    def process(self, block: np.ndarray) -> np.ndarray:
        eng = self._engine
        t0 = time.perf_counter()
        try:
            out = eng.process(block)
        except Exception as exc:
            log.exception("Erreur du moteur %s", eng.name)
            self.last_error = str(exc)
            self.bus.publish(EventType.ENGINE_ERROR, engine=eng.name, message=str(exc))
            spec = self._spec
            if spec and spec.fallback and self.auto_fallback:
                self._activate_fallback(spec, f"erreur du moteur {eng.display_name}")
            else:
                with self._lock:
                    self._engine = PassthroughEngine(StreamSettings(self.sample_rate, 20))
            return np.asarray(block, dtype=np.float32)
        dt = time.perf_counter() - t0
        self.proc_times.append(dt)
        self._check_overload(eng, dt)
        return out

    def _check_overload(self, eng: VoiceEngine, dt: float) -> None:
        budget = eng.block_frames / self.sample_rate
        now = time.monotonic()
        if dt > budget * 0.98:
            if self._overload_since is None:
                self._overload_since = now
            elif now - self._overload_since > self.overload_seconds:
                spec = self._spec
                if spec and spec.fallback and self.auto_fallback:
                    self._overload_since = None
                    self._activate_fallback(
                        spec,
                        f"{eng.display_name} trop lent pour le temps réel ({dt * 1000:.0f} ms pour {budget * 1000:.0f} ms)",
                    )
        else:
            self._overload_since = None

    def processing_stats(self) -> dict[str, float]:
        if not self.proc_times:
            return {"p50_ms": 0.0, "p95_ms": 0.0, "max_ms": 0.0, "rtf": 0.0}
        arr = np.fromiter(self.proc_times, dtype=np.float64) * 1000
        budget = self._engine.block_frames / self.sample_rate * 1000
        p95 = float(np.percentile(arr, 95))
        return {
            "p50_ms": float(np.percentile(arr, 50)),
            "p95_ms": p95,
            "max_ms": float(arr.max()),
            "rtf": p95 / budget if budget else 0.0,
        }

    def close(self) -> None:
        with self._lock:
            self._engine.close()
