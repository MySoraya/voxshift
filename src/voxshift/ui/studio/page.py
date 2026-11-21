"""Studio vocal : test micro, écoute originale/transformée, réglages en direct, calibration."""

from __future__ import annotations

import numpy as np
from PySide6.QtCore import QObject, Qt, Signal
from PySide6.QtWidgets import (QCheckBox, QComboBox, QDoubleSpinBox, QFormLayout, QGroupBox, QHBoxLayout, QInputDialog,
                               QLabel, QMessageBox, QPushButton, QRadioButton, QSlider, QSpinBox, QVBoxLayout, QWidget)

from voxshift.core.events import Event, EventType
from voxshift.ui.common import LevelMeter, Recorder, error_text, h1, muted, repeat_timer, run_async
from voxshift.voice_engine.dsp_utils import median_f0, resample, yin_f0


class _Relay(QObject):
    fire = Signal(object)


def _slider(lo: float, hi: float, step: float, value: float) -> tuple[QSlider, QLabel]:
    s = QSlider(Qt.Horizontal)
    s.setRange(int(lo / step), int(hi / step))
    s.setValue(int(round(value / step)))
    s._step = step  # type: ignore[attr-defined]
    lab = QLabel(f"{value:g}")
    lab.setMinimumWidth(48)
    s.valueChanged.connect(lambda v: lab.setText(f"{v * step:g}"))
    return s, lab


class StudioPage(QWidget):
    def __init__(self, ctrl, theme: str):
        super().__init__()
        self.ctrl = ctrl
        self.app = ctrl.app
        self.setObjectName("page")
        self.relay = _Relay()
        self.relay.fire.connect(lambda fn: fn())
        self.recorder = Recorder()
        self.sample: np.ndarray | None = None
        root = QVBoxLayout(self)
        root.setContentsMargins(24, 20, 24, 20)
        root.addWidget(h1("Studio vocal"))
        root.addWidget(muted("Testez votre micro et réglez la voix sans passer par WhatsApp. "
                             "Les enregistrements du Studio restent en mémoire et ne sont jamais écrits sur disque."))
        cols = QHBoxLayout()
        root.addLayout(cols, 1)
        left = QVBoxLayout()
        right = QVBoxLayout()
        cols.addLayout(left, 1)
        cols.addLayout(right, 1)

        # --- Test du micro
        g = QGroupBox("Test du microphone")
        gl = QVBoxLayout(g)
        self.mic_label = muted("")
        self.meter = LevelMeter(theme)
        gl.addWidget(self.mic_label)
        gl.addWidget(self.meter)
        row = QHBoxLayout()
        self.b_rec = QPushButton("● Enregistrer 6 s")
        self.b_rec.clicked.connect(self.record)
        self.b_orig = QPushButton("▶ Écouter l'original")
        self.b_orig.clicked.connect(self.play_original)
        self.b_conv = QPushButton("▶ Écouter transformé")
        self.b_conv.setObjectName("primary")
        self.b_conv.clicked.connect(self.play_converted)
        for b in (self.b_rec, self.b_orig, self.b_conv):
            row.addWidget(b)
        gl.addLayout(row)
        self.sample_label = muted("Aucun enregistrement : l'extrait de démonstration sera utilisé.")
        gl.addWidget(self.sample_label)
        left.addWidget(g)

        # --- Écoute en direct
        g2 = QGroupBox("Écoute en direct (casque recommandé : sinon effet Larsen)")
        g2l = QVBoxLayout(g2)
        self.b_live = QPushButton("▶ Activer le traitement")
        self.b_live.clicked.connect(ctrl.toggle_processing)
        self.c_monitor = QCheckBox("M'écouter dans le casque")
        self.c_monitor.toggled.connect(self._monitor_changed)
        rr = QHBoxLayout()
        self.r_proc = QRadioButton("voix transformée")
        self.r_orig = QRadioButton("voix originale")
        self.r_proc.setChecked(True)
        self.r_proc.toggled.connect(self._monitor_changed)
        rr.addWidget(self.r_proc)
        rr.addWidget(self.r_orig)
        rr.addStretch(1)
        g2l.addWidget(self.b_live)
        g2l.addWidget(self.c_monitor)
        g2l.addLayout(rr)
        self.live_label = muted("")
        g2l.addWidget(self.live_label)
        left.addWidget(g2)

        # --- Calibration
        g3 = QGroupBox("Calibration de votre voix")
        g3l = QVBoxLayout(g3)
        self.cal_label = muted("")
        b_cal = QPushButton("Mesurer ma hauteur de voix (6 s)")
        b_cal.clicked.connect(self.calibrate)
        g3l.addWidget(self.cal_label)
        g3l.addWidget(b_cal)
        left.addWidget(g3)
        left.addStretch(1)

        # --- Réglages
        g4 = QGroupBox("Réglages de la voix active")
        self.form = QFormLayout(g4)
        self.voice_label = QLabel("")
        self.form.addRow("Voix", self.voice_label)
        self.pitch_mode = QComboBox()
        self.pitch_mode.addItem("Décalage relatif (demi-tons)", "relative")
        self.pitch_mode.addItem("Hauteur cible (Hz)", "target")
        self.semitones, l1 = _slider(-24, 24, 0.5, 0)
        self.target, l2 = _slider(70, 400, 5, 200)
        self.formant, l3 = _slider(-8, 8, 0.25, 0)
        self.rms_mix, l4 = _slider(0, 1, 0.05, 0.25)
        self.speaker = QSpinBox()
        self.speaker.setRange(0, 108)
        self.monotone = QCheckBox("Hauteur constante (voix robotique)")
        self.form.addRow("Mode de hauteur", self.pitch_mode)
        self.form.addRow("Demi-tons", self._pair(self.semitones, l1))
        self.form.addRow("Hauteur cible", self._pair(self.target, l2))
        self.form.addRow("Timbre (formants)", self._pair(self.formant, l3))
        self.form.addRow("Suivi d'intensité", self._pair(self.rms_mix, l4))
        self.form.addRow("Timbre de locuteur (RVC)", self.speaker)
        self.form.addRow("", self.monotone)
        self.form.addRow(muted("Suivi d'intensité : 0 = garde exactement le rythme et les accents de votre voix ; "
                               "1 = dynamique du modèle. Les réglages s'appliquent immédiatement, sans redémarrage."))
        brow = QHBoxLayout()
        b_save = QPushButton("Enregistrer comme voix personnalisée…")
        b_save.clicked.connect(self.save_custom)
        b_reset = QPushButton("Réinitialiser")
        b_reset.clicked.connect(self.load_profile_params)
        brow.addWidget(b_save)
        brow.addWidget(b_reset)
        self.form.addRow(brow)
        right.addWidget(g4)
        right.addStretch(1)
        for w in (self.semitones, self.target, self.formant, self.rms_mix):
            w.sliderReleased.connect(self.apply_params)
            w.valueChanged.connect(lambda _=None, w=w: None if w.isSliderDown() else self.apply_params())
        self.pitch_mode.currentIndexChanged.connect(self.apply_params)
        self.speaker.valueChanged.connect(self.apply_params)
        self.monotone.toggled.connect(self.apply_params)
        self._loading = False
        self.timer = repeat_timer(self, 100, self._tick)
        self.refresh()

    @staticmethod
    def _pair(s, lab) -> QWidget:
        w = QWidget()
        lay = QHBoxLayout(w)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.addWidget(s, 1)
        lay.addWidget(lab)
        return w

    # ------------------------------------------------------------ paramètres
    def current_params(self) -> dict:
        p = {
            "pitch_mode": self.pitch_mode.currentData(),
            "semitones": self.semitones.value() * self.semitones._step,
            "target_f0_hz": self.target.value() * self.target._step,
            "formant_shift": self.formant.value() * self.formant._step,
            "rms_mix_rate": self.rms_mix.value() * self.rms_mix._step,
            "monotone": self.monotone.isChecked(),
            "robot": self.monotone.isChecked(),
        }
        prof = self.app.current_profile
        if prof and prof.engine == "rvc":
            p["speaker_id"] = self.speaker.value()
        return p

    def load_profile_params(self) -> None:
        prof = self.app.current_profile
        self._loading = True
        try:
            if prof is None:
                self.voice_label.setText("aucune — choisissez une voix dans la Bibliothèque")
                return
            info = self.app.registry.get(prof.engine)
            self.voice_label.setText(f"<b>{prof.name}</b> ({'IA' if info and info.is_ai else 'DSP'})")
            p = dict(prof.params)
            spec = self.app.converter.spec
            if spec and spec.profile_id == prof.id:
                p.update(spec.params)
            self.pitch_mode.setCurrentIndex(max(0, self.pitch_mode.findData(p.get("pitch_mode", "relative"))))
            self.semitones.setValue(int(round(float(p.get("semitones", 0)) / 0.5)))
            self.target.setValue(int(round(float(p.get("target_f0_hz", 200)) / 5)))
            self.formant.setValue(int(round(float(p.get("formant_shift", 0)) / 0.25)))
            self.rms_mix.setValue(int(round(float(p.get("rms_mix_rate", self.app.config.engine.rms_mix_rate)) / 0.05)))
            self.speaker.setValue(int(p.get("speaker_id", 0)))
            self.speaker.setEnabled(prof.engine == "rvc")
            self.monotone.setChecked(bool(p.get("monotone") or p.get("robot")))
        finally:
            self._loading = False

    def apply_params(self) -> None:
        if self._loading or self.app.current_profile is None:
            return
        self.app.converter.update_params(self.current_params())

    def save_custom(self) -> None:
        prof = self.app.current_profile
        if prof is None:
            return
        name, ok = QInputDialog.getText(self, "Voix personnalisée", "Nom de la nouvelle voix :", text=f"{prof.name} (perso)")
        if ok and name.strip():
            try:
                newp = self.app.voices.save_custom_profile(prof, name.strip(), self.current_params())
                QMessageBox.information(self, "Studio", f"Voix « {newp.name} » ajoutée à la bibliothèque.")
            except Exception as exc:
                QMessageBox.warning(self, "Studio", error_text(exc))

    # ---------------------------------------------------------------- audio
    def _device(self):
        return self.app.devices.current_input()

    def record(self) -> None:
        if self.app.pipeline.running:
            QMessageBox.information(self, "Studio", "Arrêtez d'abord le traitement en cours.")
            return
        try:
            dev = self._device()
        except Exception as exc:
            QMessageBox.warning(self, "Micro", error_text(exc))
            return
        self.b_rec.setEnabled(False)
        self.b_rec.setText("Enregistrement… parlez")

        def done(audio):
            def ui():
                self.sample = audio if audio.size else None
                self.b_rec.setEnabled(True)
                self.b_rec.setText("● Enregistrer 6 s")
                if self.sample is not None:
                    peak = float(np.max(np.abs(audio)))
                    self.sample_label.setText(f"Enregistrement en mémoire : {len(audio)/48000:.1f} s, crête {20*np.log10(max(peak,1e-9)):.0f} dBFS")
                    self.ctrl.studio_sample = self.sample
            self.relay.fire.emit(ui)

        self.recorder.record(dev.name, 6.0, done)

    def _audio(self) -> np.ndarray | None:
        return self.sample if self.sample is not None else self.ctrl.preview_source()

    def play_original(self) -> None:
        a = self._audio()
        if a is not None:
            self.ctrl.play(a)

    def play_converted(self) -> None:
        a = self._audio()
        prof = self.app.current_profile
        if a is None or prof is None:
            if prof is None:
                QMessageBox.information(self, "Studio", "Choisissez d'abord une voix dans la Bibliothèque.")
            return
        params = self.current_params()
        self.b_conv.setEnabled(False)
        self.b_conv.setText("Calcul…")

        def work():
            spec = self.app.voices.engine_spec(prof)
            spec.params.update(params)
            eng = self.app.build_engine(spec)
            try:
                from voxshift.services.voice_service import VoiceService

                n = eng.block_frames
                tail = int(eng.algorithmic_latency_s * 48000) + n
                x = np.concatenate([a, np.zeros((-len(a)) % n + tail, dtype=np.float32)])
                out = np.concatenate([eng.process(x[i:i + n]) for i in range(0, len(x), n)])
                d = max(0, int(round(eng.algorithmic_latency_s * 48000)) - n)
                return out[d:d + len(a)]
            finally:
                eng.close()

        def done(out):
            self.b_conv.setEnabled(True)
            self.b_conv.setText("▶ Écouter transformé")
            self.ctrl.play(out)

        def fail(exc):
            self.b_conv.setEnabled(True)
            self.b_conv.setText("▶ Écouter transformé")
            QMessageBox.warning(self, "Studio", error_text(exc))

        run_async(work, done, fail)

    def calibrate(self) -> None:
        if self.app.pipeline.running:
            QMessageBox.information(self, "Studio", "Arrêtez d'abord le traitement en cours.")
            return
        try:
            dev = self._device()
        except Exception as exc:
            QMessageBox.warning(self, "Micro", error_text(exc))
            return
        self.cal_label.setText("Parlez normalement pendant 6 secondes…")

        def done(audio):
            f0 = median_f0(yin_f0(resample(audio, 48000, 16000), 16000, 160)) if audio.size else None

            def ui():
                if f0 is None:
                    self.cal_label.setText("Pas assez de voix détectée : rapprochez-vous du micro et recommencez.")
                    return
                self.app.update_config("calibration", user_f0_hz=round(f0, 1))
                self.app.converter.update_params({"user_f0_hz": round(f0, 1)})
                self.refresh()
            self.relay.fire.emit(ui)

        self.recorder.record(dev.name, 6.0, done)

    def _monitor_changed(self) -> None:
        if not self.app.pipeline.running:
            return
        self.app.set_monitor(self.c_monitor.isChecked(), "processed" if self.r_proc.isChecked() else "original")

    # ----------------------------------------------------------------- état
    def refresh(self) -> None:
        try:
            self.mic_label.setText(f"Micro : {self._device().description}")
        except Exception as exc:
            self.mic_label.setText(f"Micro indisponible : {error_text(exc)}")
        f0 = self.app.config.calibration.user_f0_hz
        self.cal_label.setText(f"Hauteur moyenne enregistrée : {f0:.0f} Hz. Les voix « hauteur cible » s'y adaptent."
                               if f0 else "Non calibrée : la hauteur est estimée en continu pendant que vous parlez.")
        self.load_profile_params()

    def _tick(self) -> None:
        if self.recorder.recording:
            self.meter.set_level(self.recorder.level_db, self.recorder.level_db)

    def on_event(self, ev: Event) -> None:
        if ev.type == EventType.PIPELINE_STATS:
            s = ev.get("stats")
            self.meter.set_level(s.input_rms_db, s.input_peak_db)
            self.live_label.setText(f"{s.engine_display} · latence ≈ {s.est_latency_ms:.0f} ms · coupures {s.underruns}")
        elif ev.type == EventType.PIPELINE_STARTED:
            self.b_live.setText("■ Arrêter le traitement")
            self._monitor_changed()
        elif ev.type == EventType.PIPELINE_STOPPED:
            self.b_live.setText("▶ Activer le traitement")
            self.live_label.setText("")
        elif ev.type in (EventType.ENGINE_READY, EventType.VOICE_SELECTED, EventType.CONFIG_CHANGED, EventType.DEVICES_CHANGED):
            self.refresh()
