"""Pipeline audio temps réel.

::

    micro ──capture──▶ [anneau entrée] ──worker──▶ pré-traitement ──▶ moteur ──▶ limiteur
                                                                     │
                       ┌─────────────────────────────────────────────┴───────────┐
                       ▼                                                         ▼
            [anneau micro virtuel] ──▶ voxshift_sink ──▶ voxshift_mic      [anneau écoute] ──▶ casque (option)

Le worker lit des blocs de la taille demandée par le moteur courant (qui peut
changer à chaud). La voix originale (bypass) est servie avec un fondu de
30 ms pour éviter les clics.
"""

from __future__ import annotations

import logging
import threading
import time
from dataclasses import dataclass, field

import numpy as np

from voxshift.audio.capture import CaptureThread, SourceFactory
from voxshift.audio.playback import PlaybackThread, SinkFactory
from voxshift.audio.stream import AudioRing, LevelMeter
from voxshift.core.events import EventBus, EventType
from voxshift.voice_engine.converter import VoiceConverter
from voxshift.voice_engine.dsp_utils import db_to_gain
from voxshift.voice_engine.postprocessing import Limiter
from voxshift.voice_engine.preprocessing import HighPassFilter, NoiseGate, SpectralDenoiser

log = logging.getLogger(__name__)


@dataclass
class PipelineOptions:
    sample_rate: int = 48000
    fragment: int = 480
    input_gain_db: float = 0.0
    output_gain_db: float = 0.0
    monitor_gain_db: float = -6.0
    highpass_hz: float = 70.0
    noise_gate_db: float = -55.0
    denoise_strength: float = 0.5
    safety_ms: int = 60
    reconnect: bool = True
    monitor_source: str = "processed"  # processed | original


@dataclass
class PipelineStats:
    running: bool = False
    bypass: bool = False
    engine: str = ""
    engine_display: str = ""
    is_ai: bool = False
    profile: str = ""
    block_ms: float = 0.0
    proc_p50_ms: float = 0.0
    proc_p95_ms: float = 0.0
    rtf: float = 0.0
    algorithmic_ms: float = 0.0
    capture_ms: float = 0.0
    playback_ms: float = 0.0
    buffer_ms: float = 0.0
    est_latency_ms: float = 0.0
    input_rms_db: float = -120.0
    input_peak_db: float = -120.0
    output_rms_db: float = -120.0
    output_peak_db: float = -120.0
    clipping: bool = False
    underruns: int = 0
    overruns: int = 0
    capture_errors: int = 0
    blocks: int = 0
    uptime_s: float = 0.0
    fallback_reason: str = ""
    denoise: bool = False
    input_f0_hz: float = 0.0
    output_f0_hz: float = 0.0
    extra: dict = field(default_factory=dict)


class AudioPipeline:
    def __init__(self, converter: VoiceConverter, bus: EventBus, options: PipelineOptions | None = None):
        self.converter = converter
        self.bus = bus
        self.opt = options or PipelineOptions()
        sr = self.opt.sample_rate
        self.in_ring = AudioRing(sr * 4)
        self.out_ring = AudioRing(sr * 4)
        self.mon_ring = AudioRing(sr * 4)
        self.capture: CaptureThread | None = None
        self.playback: PlaybackThread | None = None
        self.monitor: PlaybackThread | None = None
        self._worker: threading.Thread | None = None
        self._stop = threading.Event()
        self._bypass = False
        self._bypass_gain = 0.0  # 0 = transformé, 1 = original
        self.out_meter = LevelMeter()
        self._blocks = 0
        self._t_start = 0.0
        self._stats_thread: threading.Thread | None = None
        self._lock = threading.Lock()
        self._rebuild_filters()

    def _rebuild_filters(self) -> None:
        sr = self.opt.sample_rate
        self.hpf = HighPassFilter(sr, self.opt.highpass_hz)
        self.gate = NoiseGate(sr, self.opt.noise_gate_db)
        self.denoiser = SpectralDenoiser(sr, self.opt.denoise_strength)
        self._pitch_in: list = []
        self._pitch_out: list = []
        self._f0 = (0.0, 0.0)
        self.limiter = Limiter(sr, -1.0)
        self.mon_limiter = Limiter(sr, -1.0)

    # ---------------------------------------------------------------- état
    @property
    def running(self) -> bool:
        return bool(self._worker and self._worker.is_alive())

    @property
    def bypass(self) -> bool:
        return self._bypass

    def set_bypass(self, value: bool) -> None:
        self._bypass = bool(value)
        self.bus.publish(EventType.BYPASS_CHANGED, bypass=self._bypass)
        log.info("Voix %s", "originale" if value else "transformée")

    def set_options(self, **kwargs) -> None:
        for k, v in kwargs.items():
            if hasattr(self.opt, k):
                setattr(self.opt, k, v)
        if "denoise_strength" in kwargs:
            self.denoiser.set_strength(self.opt.denoise_strength)
        if {"highpass_hz", "noise_gate_db"} & kwargs.keys():
            self.gate.set_threshold(self.opt.noise_gate_db)
            self.hpf = HighPassFilter(self.opt.sample_rate, self.opt.highpass_hz)

    # ------------------------------------------------------------- démarrage
    def start(
        self, source: SourceFactory, vmic_sink: SinkFactory | None, monitor_sink: SinkFactory | None = None
    ) -> None:
        if self.running:
            self.stop()
        self._stop.clear()
        for r in (self.in_ring, self.out_ring, self.mon_ring):
            r.clear()
        self._rebuild_filters()
        self.converter.engine.reset()
        self._blocks = 0
        self._t_start = time.monotonic()

        def cap_err(exc):
            self.bus.publish(EventType.DEVICE_LOST, kind="input", message=getattr(exc, "message", str(exc)))

        def cap_ok():
            self.bus.publish(EventType.DEVICE_RECOVERED, kind="input")

        def out_err(exc):
            self.bus.publish(EventType.DEVICE_LOST, kind="output", message=getattr(exc, "message", str(exc)))

        prebuf = self._prebuffer_frames()
        self.capture = CaptureThread(
            source, self.in_ring, self.opt.fragment, on_error=cap_err, on_recovered=cap_ok, reconnect=self.opt.reconnect
        )
        if vmic_sink is not None:
            self.playback = PlaybackThread(
                vmic_sink,
                self.out_ring,
                prebuf,
                self.opt.fragment,
                on_error=out_err,
                reconnect=self.opt.reconnect,
                name="vmic-playback",
            )
        if monitor_sink is not None:
            self.monitor = PlaybackThread(
                monitor_sink,
                self.mon_ring,
                prebuf,
                self.opt.fragment,
                on_error=out_err,
                reconnect=self.opt.reconnect,
                name="monitor-playback",
            )
        self._worker = threading.Thread(target=self._work, name="voice-worker", daemon=True)
        for t in (self.playback, self.monitor):
            if t:
                t.start()
        self._worker.start()
        self.capture.start()
        self._stats_thread = threading.Thread(target=self._stats_loop, name="pipeline-stats", daemon=True)
        self._stats_thread.start()
        self.bus.publish(EventType.PIPELINE_STARTED)
        log.info(
            "Pipeline démarré (bloc %d ms, pré-remplissage %d ms)",
            1000 * self.converter.block_frames // self.opt.sample_rate,
            1000 * prebuf // self.opt.sample_rate,
        )

    def _prebuffer_frames(self) -> int:
        # Le moteur livre des blocs entiers : la marge couvre la variabilité du calcul.
        return int(self.opt.sample_rate * self.opt.safety_ms / 1000)

    def stop(self) -> None:
        """Arrêt propre : capture d'abord, puis worker, puis sorties."""
        self._stop.set()
        if self.capture:
            self.capture.stop()
        self.in_ring.wake()
        if self._worker:
            self._worker.join(timeout=5)
        for t in (self.playback, self.monitor):
            if t:
                t.stop()
        self.capture = self.playback = self.monitor = None
        self._worker = None
        if self._stats_thread:
            self._stats_thread.join(timeout=2)
            self._stats_thread = None
        self.bus.publish(EventType.PIPELINE_STOPPED)
        log.info("Pipeline arrêté")

    def set_monitor(self, sink: SinkFactory | None, source: str | None = None) -> None:
        """Active/désactive l'écoute de contrôle à chaud."""
        if source:
            self.opt.monitor_source = source
        if self.monitor:
            self.monitor.stop()
            self.monitor = None
        self.mon_ring.clear()
        if sink is not None and self.running:
            self.monitor = PlaybackThread(
                sink,
                self.mon_ring,
                self._prebuffer_frames(),
                self.opt.fragment,
                reconnect=self.opt.reconnect,
                name="monitor-playback",
            )
            self.monitor.start()

    # ---------------------------------------------------------------- worker
    def _work(self) -> None:
        sr = self.opt.sample_rate
        fade_len = int(0.03 * sr)
        while not self._stop.is_set():
            n = self.converter.block_frames
            block = self.in_ring.wait_read(n, timeout=0.2)
            if block is None:
                continue
            try:
                x = block * db_to_gain(self.opt.input_gain_db) if self.opt.input_gain_db else block
                x = self.hpf.process(x)
                x = self.denoiser.process(x)
                x = self.gate.process(x)
                y = self.converter.process(x)
                if len(y) != n:  # sécurité : un moteur doit renvoyer la même taille
                    y = np.resize(y, n)
                # Fondu entre voix transformée et originale
                target = 1.0 if self._bypass else 0.0
                if target != self._bypass_gain or target == 1.0:
                    g = np.full(n, target, dtype=np.float32)
                    m = min(fade_len, n)
                    g[:m] = np.linspace(self._bypass_gain, target, m, dtype=np.float32)
                    y = y * (1 - g) + x * g
                    self._bypass_gain = target
                y = self.limiter.process(y * db_to_gain(self.opt.output_gain_db))
                self.out_meter.update(y)
                self._keep_for_pitch(x, y)
                if self.playback:
                    self.out_ring.write(y)
                if self.monitor:
                    mon = y if self.opt.monitor_source == "processed" else x
                    self.mon_ring.write(self.mon_limiter.process(mon * db_to_gain(self.opt.monitor_gain_db)))
                self._blocks += 1
            except Exception:
                log.exception("Erreur dans le traitement d'un bloc")
                self.bus.publish(EventType.PIPELINE_ERROR, message="erreur de traitement (voir journaux)")

    def _keep_for_pitch(self, x: np.ndarray, y: np.ndarray) -> None:
        keep = int(0.4 * self.opt.sample_rate)
        for buf, sig in ((self._pitch_in, x), (self._pitch_out, y)):
            buf.append(sig.copy())
            while sum(len(b) for b in buf) > keep and len(buf) > 1:
                buf.pop(0)

    def _measure_pitch(self) -> tuple[float, float]:
        """Hauteur médiane des 400 dernières ms (entrée, sortie), 0 si pas de voix."""
        from voxshift.voice_engine.dsp_utils import resample, yin_f0

        res = []
        for buf in (list(self._pitch_in), list(self._pitch_out)):
            if not buf:
                res.append(0.0)
                continue
            sig = resample(np.concatenate(buf), self.opt.sample_rate, 16000)
            f0 = yin_f0(sig, 16000, 160)
            v = f0[f0 > 0]
            res.append(float(np.median(v)) if v.size >= 8 else 0.0)
        return res[0], res[1]

    # ----------------------------------------------------------- statistiques
    def stats(self) -> PipelineStats:
        sr = self.opt.sample_rate
        eng = self.converter.engine
        ps = self.converter.processing_stats()
        cap = self.capture
        pb = self.playback
        buffer_ms = 1000 * self.out_ring.level / sr
        st = PipelineStats(
            running=self.running,
            bypass=self._bypass,
            engine=eng.name,
            engine_display=eng.display_name,
            is_ai=eng.is_ai,
            profile=self.converter.spec.profile_name if self.converter.spec else "",
            block_ms=1000 * eng.block_frames / sr,
            proc_p50_ms=ps["p50_ms"],
            proc_p95_ms=ps["p95_ms"],
            rtf=ps["rtf"],
            algorithmic_ms=1000 * eng.algorithmic_latency_s,
            capture_ms=1000 * (cap.latency_s if cap else 0.0),
            playback_ms=1000 * (pb.latency_s if pb else 0.0),
            buffer_ms=buffer_ms,
            input_rms_db=cap.meter.rms_db if cap else -120.0,
            input_peak_db=cap.meter.peak_db if cap else -120.0,
            output_rms_db=self.out_meter.rms_db,
            output_peak_db=self.out_meter.peak_db,
            clipping=bool(cap and cap.meter.clip),
            underruns=(pb.underruns if pb else 0),
            overruns=self.in_ring.overruns + self.out_ring.overruns,
            capture_errors=cap.errors if cap else 0,
            blocks=self._blocks,
            uptime_s=time.monotonic() - self._t_start if self.running else 0.0,
            fallback_reason=self.converter.fallback_reason,
            denoise=self.denoiser.enabled,
            input_f0_hz=self._f0[0],
            output_f0_hz=self._f0[1],
        )
        # Estimation : retard algorithmique + calcul (p50) + tampon de sortie + tampons serveur
        dn_ms = 1000 * self.denoiser.latency_frames / sr if self.denoiser.enabled else 0.0
        st.est_latency_ms = st.algorithmic_ms + dn_ms + st.proc_p50_ms + st.buffer_ms + st.capture_ms + st.playback_ms
        return st

    def _stats_loop(self) -> None:
        n = 0
        while not self._stop.wait(0.25):
            n += 1
            if n % 2 == 0:
                try:
                    self._f0 = self._measure_pitch()
                except Exception:  # pragma: no cover
                    self._f0 = (0.0, 0.0)
            try:
                self.bus.publish(EventType.PIPELINE_STATS, stats=self.stats())
            except Exception:  # pragma: no cover
                log.exception("Statistiques indisponibles")
