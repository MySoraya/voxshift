"""Dialogues de clonage de voix (OpenVoice V2) : création avec consentement, conversion d'enregistrements."""

from __future__ import annotations

import datetime as dt
from pathlib import Path

from PySide6.QtCore import QObject, Signal
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QFileDialog,
    QFormLayout,
    QFrame,
    QHBoxLayout,
    QLineEdit,
    QMessageBox,
    QPlainTextEdit,
    QProgressBar,
    QPushButton,
    QVBoxLayout,
)

from voxshift.services.voice_service import CONSENT_TEXT, Consent
from voxshift.ui.common import Recorder, error_text, muted, run_async


class _Relay(QObject):
    fire = Signal(object)


class AudioSourcePicker(QFrame):
    """Source audio : enregistrement micro (en mémoire uniquement) ou fichier WAV."""

    def __init__(self, app, seconds: int, parent=None):
        super().__init__(parent)
        self.app = app
        self.seconds = seconds
        self.audio = None
        self.recorder = Recorder()
        self.relay = _Relay()
        self.relay.fire.connect(lambda fn: fn())
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        row = QHBoxLayout()
        self.b_rec = QPushButton(f"● Enregistrer au micro ({seconds} s max)")
        self.b_rec.clicked.connect(self._record)
        self.b_stop = QPushButton("■ Arrêter")
        self.b_stop.setEnabled(False)
        self.b_stop.clicked.connect(self.recorder.stop)
        self.b_file = QPushButton("Choisir un fichier WAV…")
        self.b_file.clicked.connect(self._file)
        for b in (self.b_rec, self.b_stop, self.b_file):
            row.addWidget(b)
        lay.addLayout(row)
        self.label = muted("Aucun audio choisi.")
        lay.addWidget(self.label)

    def _record(self) -> None:
        try:
            dev = self.app.devices.current_input()
        except Exception as exc:
            QMessageBox.warning(self, "Micro", error_text(exc))
            return
        self.b_rec.setEnabled(False)
        self.b_stop.setEnabled(True)
        self.label.setText(
            "Enregistrement en cours… parlez normalement, sans musique ni bruit. « Arrêter » pour finir."
        )

        def done(audio):
            def ui():
                self.b_rec.setEnabled(True)
                self.b_stop.setEnabled(False)
                self.audio = audio if audio.size else None
                self.label.setText(
                    f"Enregistré : {len(audio) / 48000:.1f} s (en mémoire uniquement)."
                    if audio.size
                    else "Échec de l'enregistrement."
                )

            self.relay.fire.emit(ui)

        self.recorder.record(dev.name, float(self.seconds), done)

    def _file(self) -> None:
        from voxshift.audio.audio_io import read_wav

        path, _ = QFileDialog.getOpenFileName(self, "Fichier audio", str(Path.home()), "Audio WAV (*.wav)")
        if path:
            try:
                self.audio, _ = read_wav(Path(path), 48000)
                self.label.setText(f"{Path(path).name} : {len(self.audio) / 48000:.1f} s")
            except Exception as exc:
                QMessageBox.warning(self, "Fichier", error_text(exc))


class CloneDialog(QDialog):
    def __init__(self, app, parent=None):
        super().__init__(parent)
        self.app = app
        self.setWindowTitle("Cloner une voix (sans entraînement)")
        self.setMinimumWidth(620)
        form = QFormLayout(self)
        form.addRow(
            muted(
                "La personne parle 20 à 60 secondes (30 s conseillées), d'une voix naturelle, dans une pièce calme. "
                "Seule son empreinte vocale (256 nombres) est conservée : l'enregistrement n'est jamais écrit sur disque."
            )
        )
        self.name = QLineEdit()
        self.identity = QComboBox()
        self.identity.addItem("Une autre personne (son consentement est obligatoire)", "real-person")
        self.identity.addItem("Ma propre voix", "self")
        self.source = AudioSourcePicker(app, 60)
        form.addRow("Nom de la voix", self.name)
        form.addRow("Voix de", self.identity)
        form.addRow("Extrait de référence", self.source)
        self.consent_box = QFrame()
        cf = QFormLayout(self.consent_box)
        self.subject = QLineEdit()
        self.date = QLineEdit(dt.date.today().isoformat())
        self.scope = QLineEdit("Messages et appels avec des interlocuteurs informés")
        self.declared = QLineEdit()
        self.evidence = QLineEdit()
        b_ev = QPushButton("Parcourir…")
        b_ev.clicked.connect(self._pick_evidence)
        r = QHBoxLayout()
        r.addWidget(self.evidence, 1)
        r.addWidget(b_ev)
        stmt = QPlainTextEdit(CONSENT_TEXT)
        stmt.setReadOnly(True)
        stmt.setMaximumHeight(90)
        self.agree = QCheckBox("Je certifie l'exactitude de cette déclaration")
        cf.addRow("Personne concernée", self.subject)
        cf.addRow("Date de son accord", self.date)
        cf.addRow("Usage autorisé", self.scope)
        cf.addRow("Déclaré par (vous)", self.declared)
        cf.addRow("Justificatif (conseillé)", r)
        cf.addRow(stmt)
        cf.addRow(self.agree)
        form.addRow(self.consent_box)
        self.identity.currentIndexChanged.connect(
            lambda: self.consent_box.setVisible(self.identity.currentData() == "real-person")
        )
        self.status = muted("")
        form.addRow(self.status)
        self.bb = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        self.bb.button(QDialogButtonBox.Ok).setText("Créer la voix")
        self.bb.accepted.connect(self._create)
        self.bb.rejected.connect(self.reject)
        form.addRow(self.bb)

    def _pick_evidence(self) -> None:
        path, _ = QFileDialog.getOpenFileName(
            self, "Justificatif", str(Path.home()), "Fichiers (*.pdf *.png *.jpg *.jpeg *.txt)"
        )
        if path:
            self.evidence.setText(path)

    def _create(self) -> None:
        if not self.name.text().strip() or self.source.audio is None:
            QMessageBox.warning(self, "Clonage", "Indiquez un nom et enregistrez (ou choisissez) un extrait.")
            return
        consent = None
        identity = self.identity.currentData()
        if identity == "real-person":
            if not self.agree.isChecked():
                QMessageBox.warning(self, "Consentement", "La déclaration de consentement doit être cochée.")
                return
            consent = Consent(
                self.subject.text().strip(),
                self.date.text().strip(),
                self.scope.text().strip(),
                self.declared.text().strip(),
                evidence_file=self.evidence.text().strip() or None,
            )
        name, audio = self.name.text().strip(), self.source.audio
        self.bb.setEnabled(False)
        self.status.setText("Calcul de l'empreinte vocale…")

        def work():
            self.app.ensure_torch()
            return self.app.voices.create_cloned_voice(name, audio, 48000, consent, identity)

        def done(prof):
            self.source.audio = None
            QMessageBox.information(
                self, "Clonage", f"Voix « {prof.name} » créée. Utilisez « Convertir un enregistrement… » sur sa carte."
            )
            self.accept()

        def fail(exc):
            self.bb.setEnabled(True)
            self.status.setText("")
            QMessageBox.warning(self, "Clonage refusé", error_text(exc))

        run_async(work, done, fail)


class ConvertDialog(QDialog):
    def __init__(self, app, ctrl, prof, parent=None):
        super().__init__(parent)
        self.app, self.ctrl, self.prof = app, ctrl, prof
        self.result = None
        self.setWindowTitle(f"Convertir dans la voix « {prof.name} »")
        self.setMinimumWidth(580)
        lay = QVBoxLayout(self)
        lay.addWidget(
            muted(
                "Enregistrez votre message (ou choisissez un fichier) : il est redit avec le timbre de cette voix, "
                "en gardant vos mots, votre rythme et votre intonation. Calcul ≈ 0,7 s par seconde d'audio."
            )
        )
        self.source = AudioSourcePicker(app, 120)
        lay.addWidget(self.source)
        row = QHBoxLayout()
        self.b_conv = QPushButton("Convertir")
        self.b_conv.setObjectName("primary")
        self.b_conv.clicked.connect(self._convert)
        self.b_play = QPushButton("▶ Écouter")
        self.b_play.setEnabled(False)
        self.b_play.clicked.connect(lambda: self.ctrl.play(self.result))
        self.b_save = QPushButton("Enregistrer sous… (.ogg pour WhatsApp, .wav)")
        self.b_save.setEnabled(False)
        self.b_save.clicked.connect(self._save)
        for b in (self.b_conv, self.b_play, self.b_save):
            row.addWidget(b)
        lay.addLayout(row)
        self.progress = QProgressBar()
        self.progress.setRange(0, 100)
        lay.addWidget(self.progress)
        self.relay = _Relay()
        self.relay.fire.connect(lambda fn: fn())
        bb = QDialogButtonBox(QDialogButtonBox.Close)
        bb.rejected.connect(self.reject)
        lay.addWidget(bb)

    def _convert(self) -> None:
        if self.source.audio is None:
            QMessageBox.information(self, "Conversion", "Enregistrez ou choisissez d'abord un audio.")
            return
        audio = self.source.audio
        self.b_conv.setEnabled(False)
        self.progress.setValue(0)

        def prog(f):
            self.relay.fire.emit(lambda: self.progress.setValue(int(f * 100)))

        def work():
            self.app.ensure_torch()
            return self.app.voices.clone_convert(self.prof, audio, 48000, progress=prog)

        def done(y):
            self.result = y
            for b in (self.b_conv, self.b_play, self.b_save):
                b.setEnabled(True)
            self.progress.setValue(100)

        def fail(exc):
            self.b_conv.setEnabled(True)
            QMessageBox.warning(self, "Conversion", error_text(exc))

        run_async(work, done, fail)

    def _save(self) -> None:
        from voxshift.audio.audio_io import export_audio

        path, _ = QFileDialog.getSaveFileName(
            self,
            "Enregistrer",
            str(Path.home() / f"message-{self.prof.id}.ogg"),
            "Opus pour WhatsApp (*.ogg);;WAV (*.wav);;MP3 (*.mp3)",
        )
        if path:
            try:
                export_audio(Path(path), self.app.finalize_export(self.result, "voix clonée"), 48000)
                self.ctrl.status(f"Enregistré : {path}")
            except Exception as exc:
                QMessageBox.warning(self, "Enregistrer", error_text(exc))
