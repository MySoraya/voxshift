"""Bibliothèque vocale : catalogue, catégories, préécoute, sélection, import, modèles."""

from __future__ import annotations

import contextlib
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
    QLabel,
    QLineEdit,
    QMessageBox,
    QPlainTextEdit,
    QProgressBar,
    QPushButton,
    QScrollArea,
    QVBoxLayout,
    QWidget,
)

from voxshift.core.events import Event, EventType
from voxshift.services.voice_service import CATEGORIES, CONSENT_TEXT, Consent
from voxshift.ui.common import error_text, h1, h2, muted, run_async


class _Relay(QObject):
    fire = Signal(object)


class VoiceCard(QFrame):
    def __init__(
        self,
        page: VoiceLibraryPage,
        prof,
        available: bool,
        why: str,
        is_ai: bool,
        selected: bool,
        realtime: bool = True,
    ):
        super().__init__()
        self.setObjectName("card")
        lay = QVBoxLayout(self)
        lay.setContentsMargins(14, 12, 14, 12)
        top = QHBoxLayout()
        name = QLabel(f"<b>{prof.name}</b>")
        badge = QLabel(("IA" if is_ai else "DSP") + ("" if realtime else " · fichiers"))
        badge.setStyleSheet(
            "padding:2px 8px;border-radius:8px;background:%s;color:white;font-weight:600;"
            % ("#5b6cff" if is_ai else "#6b7394")
        )
        badge.setToolTip(
            "Conversion par réseau de neurones (RVC)" if is_ai else "Traitement du signal classique, sans IA"
        )
        top.addWidget(name, 1)
        if selected:
            cur = QLabel("✔ active")
            cur.setStyleSheet("color:#2ecc8f;font-weight:600;")
            top.addWidget(cur)
        top.addWidget(badge)
        lay.addLayout(top)
        cat = muted(f"{prof.category}{' · voix importée' if not prof.builtin else ''}")
        lay.addWidget(cat)
        desc = muted(prof.description)
        lay.addWidget(desc)
        if prof.requires_consent and prof.consent:
            lay.addWidget(
                muted(
                    f"Consentement de {prof.consent.subject_name} du {prof.consent.granted_on} ({prof.consent.scope})"
                )
            )
        if not available:
            warn = QLabel(f"Indisponible : {why}")
            warn.setStyleSheet("color:#f5b544;")
            lay.addWidget(warn)
        btns = QHBoxLayout()
        self.b_prev = QPushButton("▶ Préécouter")
        self.b_prev.setEnabled(available)
        self.b_prev.clicked.connect(lambda: page.preview(prof.id, self.b_prev))
        btns.addWidget(self.b_prev)
        if realtime:
            b_sel = QPushButton("Sélectionner")
            b_sel.setObjectName("primary")
            b_sel.setEnabled(available and not selected)
            b_sel.clicked.connect(lambda: page.select(prof.id))
            btns.addWidget(b_sel)
        else:
            b_conv = QPushButton("Convertir un enregistrement…")
            b_conv.setObjectName("primary")
            b_conv.setEnabled(available)
            b_conv.setToolTip(
                "Sur cet ordinateur, cette voix ne peut pas servir en appel direct (calcul trop lent, mesuré)."
            )
            b_conv.clicked.connect(lambda: page.convert_dialog(prof))
            btns.addWidget(b_conv)
        if not prof.builtin:
            b_del = QPushButton("Supprimer")
            b_del.clicked.connect(lambda: page.delete(prof.id))
            btns.addWidget(b_del)
        btns.addStretch(1)
        lay.addLayout(btns)


class ImportDialog(QDialog):
    """Import d'un modèle RVC avec déclaration de consentement."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Importer un modèle vocal RVC")
        self.setMinimumWidth(560)
        form = QFormLayout(self)
        self.name = QLineEdit()
        self.cat = QComboBox()
        self.cat.addItems([c for c in CATEGORIES if c != "Original"])
        self.cat.setCurrentText("Naturel personnalisé")
        self.desc = QLineEdit()
        self.pth = QLineEdit()
        b_pth = QPushButton("Parcourir…")
        b_pth.clicked.connect(lambda: self._pick(self.pth, "Modèle RVC (*.pth)"))
        row = QHBoxLayout()
        row.addWidget(self.pth, 1)
        row.addWidget(b_pth)
        self.index = QLineEdit()
        b_idx = QPushButton("Parcourir…")
        b_idx.clicked.connect(lambda: self._pick(self.index, "Index faiss (*.index)"))
        row2 = QHBoxLayout()
        row2.addWidget(self.index, 1)
        row2.addWidget(b_idx)
        self.identity = QComboBox()
        self.identity.addItem("Ma propre voix", "self")
        self.identity.addItem("Voix d'une autre personne réelle (consentement requis)", "real-person")
        self.identity.addItem("Voix synthétique / sans personne identifiable", "synthetic")
        self.identity.currentIndexChanged.connect(self._toggle_consent)
        form.addRow("Nom de la voix", self.name)
        form.addRow("Catégorie", self.cat)
        form.addRow("Description", self.desc)
        form.addRow("Fichier .pth", row)
        form.addRow("Index (optionnel)", row2)
        form.addRow("Origine de la voix", self.identity)
        self.consent_box = QFrame()
        cf = QFormLayout(self.consent_box)
        self.subject = QLineEdit()
        self.date = QLineEdit(dt.date.today().isoformat())
        self.scope = QLineEdit("Usage personnel dans des appels avec des interlocuteurs informés")
        self.declared = QLineEdit()
        self.evidence = QLineEdit()
        b_ev = QPushButton("Parcourir…")
        b_ev.clicked.connect(lambda: self._pick(self.evidence, "Justificatif (*.pdf *.png *.jpg *.txt)"))
        row3 = QHBoxLayout()
        row3.addWidget(self.evidence, 1)
        row3.addWidget(b_ev)
        stmt = QPlainTextEdit(CONSENT_TEXT)
        stmt.setReadOnly(True)
        stmt.setMaximumHeight(90)
        self.agree = QCheckBox("Je certifie l'exactitude de cette déclaration")
        cf.addRow("Personne concernée", self.subject)
        cf.addRow("Date du consentement", self.date)
        cf.addRow("Usage autorisé", self.scope)
        cf.addRow("Déclaré par (vous)", self.declared)
        cf.addRow("Justificatif", row3)
        cf.addRow(stmt)
        cf.addRow(self.agree)
        form.addRow(self.consent_box)
        self.consent_box.hide()
        form.addRow(
            muted(
                "N'utilisez jamais une voix pour vous faire passer pour quelqu'un. "
                "Le fichier est vérifié (chargement sans exécution de code) avant d'être copié."
            )
        )
        bb = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        bb.accepted.connect(self._accept)
        bb.rejected.connect(self.reject)
        form.addRow(bb)

    def _pick(self, line: QLineEdit, flt: str) -> None:
        path, _ = QFileDialog.getOpenFileName(self, "Choisir un fichier", str(Path.home()), flt)
        if path:
            line.setText(path)

    def _toggle_consent(self) -> None:
        self.consent_box.setVisible(self.identity.currentData() == "real-person")

    def _accept(self) -> None:
        if not self.name.text().strip() or not Path(self.pth.text()).is_file():
            QMessageBox.warning(self, "Import", "Indiquez un nom et un fichier .pth existant.")
            return
        if self.identity.currentData() == "real-person" and not self.agree.isChecked():
            QMessageBox.warning(self, "Consentement", "La déclaration de consentement doit être cochée.")
            return
        self.accept()

    def consent(self) -> Consent | None:
        if self.identity.currentData() != "real-person":
            return None
        return Consent(
            self.subject.text().strip(),
            self.date.text().strip(),
            self.scope.text().strip(),
            self.declared.text().strip(),
            evidence_file=self.evidence.text().strip() or None,
        )


class VoiceLibraryPage(QWidget):
    def __init__(self, ctrl, theme: str):
        super().__init__()
        self.ctrl = ctrl
        self.app = ctrl.app
        self.setObjectName("page")
        self.relay = _Relay()
        self.relay.fire.connect(lambda fn: fn())
        root = QVBoxLayout(self)
        root.setContentsMargins(24, 20, 24, 20)
        top = QHBoxLayout()
        top.addWidget(h1("Bibliothèque vocale"), 1)
        self.filter = QComboBox()
        self.filter.currentIndexChanged.connect(self.refresh)
        b_import = QPushButton("Importer un modèle RVC…")
        b_import.clicked.connect(self.import_model)
        b_clone = QPushButton("Cloner une voix…")
        b_clone.setObjectName("primary")
        b_clone.clicked.connect(self.clone_dialog)
        top.addWidget(QLabel("Catégorie"))
        top.addWidget(self.filter)
        top.addWidget(b_import)
        top.addWidget(b_clone)
        root.addLayout(top)
        root.addWidget(
            muted(
                "Préécoute : un extrait de démonstration (ou votre enregistrement du Studio) est transformé "
                "avec le même moteur que pendant un appel, puis joué sur la sortie d'écoute."
            )
        )

        self.models_box = QFrame()
        self.models_box.setObjectName("card")
        mb = QVBoxLayout(self.models_box)
        mb.addWidget(h2("Modèles IA"))
        self.models_label = muted("")
        mb.addWidget(self.models_label)
        row = QHBoxLayout()
        self.b_download = QPushButton("Télécharger les modèles requis")
        self.b_download.clicked.connect(self.download_models)
        self.progress = QProgressBar()
        self.progress.hide()
        row.addWidget(self.b_download)
        row.addWidget(self.progress, 1)
        mb.addLayout(row)
        root.addWidget(self.models_box)

        self.scroll = QScrollArea()
        self.scroll.setWidgetResizable(True)
        self.list_host = QWidget()
        self.list_lay = QVBoxLayout(self.list_host)
        self.list_lay.setSpacing(10)
        self.scroll.setWidget(self.list_host)
        root.addWidget(self.scroll, 1)
        self._fill_filter()
        self.refresh()

    def _fill_filter(self) -> None:
        cur = self.filter.currentData()
        self.filter.blockSignals(True)
        self.filter.clear()
        self.filter.addItem("Toutes", None)
        for c in self.app.voices.categories():
            self.filter.addItem(c, c)
        idx = self.filter.findData(cur)
        self.filter.setCurrentIndex(max(0, idx))
        self.filter.blockSignals(False)

    def refresh(self) -> None:
        while self.list_lay.count():
            w = self.list_lay.takeAt(0).widget()
            if w:
                w.deleteLater()
        cur = self.app.current_profile.id if self.app.current_profile else None
        for prof in self.app.voices.list(self.filter.currentData()):
            ok, why = self.app.voices.model_available(prof)
            info = self.app.registry.get(prof.engine)
            self.list_lay.addWidget(
                VoiceCard(
                    self,
                    prof,
                    ok,
                    why,
                    bool(info and info.is_ai),
                    prof.id == cur,
                    bool(info.realtime) if info else True,
                )
            )
        self.list_lay.addStretch(1)
        missing = [s for s in self.app.models.all_status() if s.entry.required and not s.installed]
        if missing:
            size = sum(s.entry.total_size for s in missing) / 1e6
            self.models_label.setText(
                f"Modèles requis manquants : {', '.join(s.entry.id for s in missing)} ({size:.0f} Mo). "
                "Le téléchargement n'a lieu que si vous cliquez."
            )
            self.b_download.setEnabled(True)
        else:
            self.models_label.setText(
                "Tous les modèles requis sont installés (HuBERT, RMVPE, générateur RVC v2 — licence MIT). "
                "Les voix intégrées utilisent les timbres du corpus VCTK (CC BY 4.0)."
            )
            self.b_download.setEnabled(False)

    # ---------------------------------------------------------------- actions
    def preview(self, profile_id: str, button: QPushButton) -> None:
        audio = self.ctrl.preview_source()
        if audio is None:
            return
        button.setEnabled(False)
        button.setText("Calcul…")

        def done(out):
            button.setText("■ Arrêter")
            button.setEnabled(True)

            def ended():
                self.relay.fire.emit(lambda: (button.setText("▶ Préécouter"), button.setEnabled(True)))

            with contextlib.suppress(RuntimeError):
                button.clicked.disconnect()
            button.clicked.connect(lambda: self._stop_preview(profile_id, button))
            self.ctrl.play(out, on_end=ended)

        def fail(exc):
            button.setText("▶ Préécouter")
            button.setEnabled(True)
            QMessageBox.warning(self, "Préécoute", error_text(exc))

        run_async(lambda: self.app.preview(profile_id, audio), done, fail)

    def _stop_preview(self, profile_id: str, button: QPushButton) -> None:
        self.ctrl.player.stop()
        with contextlib.suppress(RuntimeError):
            button.clicked.disconnect()
        button.clicked.connect(lambda: self.preview(profile_id, button))
        button.setText("▶ Préécouter")

    def select(self, profile_id: str) -> None:
        self.ctrl.select_voice(profile_id)

    def delete(self, profile_id: str) -> None:
        if (
            QMessageBox.question(self, "Supprimer", "Supprimer définitivement cette voix importée et ses fichiers ?")
            == QMessageBox.Yes
        ):
            try:
                self.app.voices.delete_user_voice(profile_id)
            except Exception as exc:
                QMessageBox.warning(self, "Supprimer", error_text(exc))

    def import_model(self) -> None:
        dlg = ImportDialog(self)
        if dlg.exec() != QDialog.Accepted:
            return
        name, cat, desc = dlg.name.text().strip(), dlg.cat.currentText(), dlg.desc.text().strip()
        pth, idx = Path(dlg.pth.text()), (Path(dlg.index.text()) if dlg.index.text().strip() else None)
        identity, consent = dlg.identity.currentData(), dlg.consent()
        run_async(
            lambda: self.app.voices.import_rvc_model(name, cat, desc, pth, consent, identity, idx),
            lambda p: QMessageBox.information(self, "Import", f"Voix « {p.name} » importée."),
            lambda e: QMessageBox.warning(self, "Import refusé", error_text(e)),
        )

    def clone_dialog(self) -> None:
        from voxshift.ui.voice_library.clone_dialogs import CloneDialog

        CloneDialog(self.app, self).exec()

    def convert_dialog(self, prof) -> None:
        from voxshift.ui.voice_library.clone_dialogs import ConvertDialog

        ConvertDialog(self.app, self.ctrl, prof, self).exec()

    def download_models(self) -> None:
        ids = [m for m, e in self.app.models.entries.items() if e.required]
        self.b_download.setEnabled(False)
        self.progress.show()
        self.progress.setRange(0, 1000)

        def prog(mid, done, total):
            self.relay.fire.emit(
                lambda: (
                    self.progress.setValue(int(1000 * done / max(total, 1))),
                    self.progress.setFormat(f"{mid} : %p %"),
                )
            )

        def work():
            for mid in ids:
                self.app.models.download(mid, prog)

        def done(_):
            self.progress.hide()
            self.refresh()
            QMessageBox.information(self, "Modèles", "Modèles téléchargés et vérifiés (SHA-256).")

        def fail(exc):
            self.progress.hide()
            self.b_download.setEnabled(True)
            QMessageBox.warning(self, "Téléchargement", error_text(exc))

        run_async(work, done, fail)

    def on_event(self, ev: Event) -> None:
        if ev.type in (
            EventType.VOICE_LIBRARY_CHANGED,
            EventType.ENGINE_READY,
            EventType.VOICE_SELECTED,
            EventType.CONFIG_CHANGED,
        ):
            self._fill_filter()
            self.refresh()
