"""Diagnostic : dépendances, PipeWire, micro virtuel, modèles, journaux, rapport matériel, mesure."""

from __future__ import annotations

import time
from pathlib import Path

import numpy as np
from PySide6.QtCore import QObject, Qt, Signal
from PySide6.QtGui import QColor
from PySide6.QtWidgets import (
    QCheckBox,
    QFileDialog,
    QHBoxLayout,
    QHeaderView,
    QMessageBox,
    QPlainTextEdit,
    QPushButton,
    QSplitter,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from voxshift.core.events import Event
from voxshift.core.logging import get_memory_handler
from voxshift.services.diagnostic_service import DiagnosticService
from voxshift.ui.common import error_text, h1, h2, muted, run_async
from voxshift.ui.theme import palette


class _Relay(QObject):
    line = Signal(str, int)


class DiagnosticsPage(QWidget):
    def __init__(self, ctrl, theme: str):
        super().__init__()
        self.ctrl = ctrl
        self.app = ctrl.app
        self.c = palette(theme)
        self.setObjectName("page")
        self.report = None
        root = QVBoxLayout(self)
        root.setContentsMargins(24, 20, 24, 20)
        top = QHBoxLayout()
        top.addWidget(h1("Diagnostic"), 1)
        self.b_run = QPushButton("Lancer le diagnostic")
        self.b_run.setObjectName("primary")
        self.b_run.clicked.connect(lambda: self.run(False, False))
        b_sha = QPushButton("Vérifier les modèles (SHA-256)")
        b_sha.clicked.connect(lambda: self.run(True, False))
        b_sig = QPushButton("Tester le micro virtuel")
        b_sig.clicked.connect(lambda: self.run(False, True))
        b_bench = QPushButton("Mesurer la voix active")
        b_bench.clicked.connect(self.bench)
        b_exp = QPushButton("Exporter le rapport…")
        b_exp.clicked.connect(self.export)
        b_audit = QPushButton("Registre d'audit…")
        b_audit.clicked.connect(self.audit)
        b_wm = QPushButton("Vérifier un fichier (tatouage)…")
        b_wm.clicked.connect(self.check_watermark)
        for b in (b_sha, b_sig, b_bench, b_audit, b_wm, b_exp, self.b_run):
            top.addWidget(b)
        root.addLayout(top)
        root.addWidget(
            muted(
                "Le rapport ne contient ni audio ni contenu de conversation. Il peut être partagé pour obtenir de l'aide."
            )
        )
        split = QSplitter(Qt.Vertical)
        up = QWidget()
        ul = QVBoxLayout(up)
        ul.setContentsMargins(0, 0, 0, 0)
        self.table = QTableWidget(0, 3)
        self.table.setHorizontalHeaderLabels(["Élément", "État", "Détail"])
        self.table.horizontalHeader().setSectionResizeMode(2, QHeaderView.Stretch)
        self.table.verticalHeader().hide()
        self.table.setEditTriggers(QTableWidget.NoEditTriggers)
        ul.addWidget(self.table, 1)
        self.hw = muted("")
        ul.addWidget(self.hw)
        self.bench_label = muted("")
        ul.addWidget(self.bench_label)
        split.addWidget(up)
        low = QWidget()
        ll = QVBoxLayout(low)
        ll.setContentsMargins(0, 0, 0, 0)
        lr = QHBoxLayout()
        lr.addWidget(h2("Journaux"), 1)
        self.only_err = QCheckBox("Erreurs et avertissements seulement")
        self.only_err.toggled.connect(self._reload_logs)
        lr.addWidget(self.only_err)
        ll.addLayout(lr)
        self.logs = QPlainTextEdit()
        self.logs.setReadOnly(True)
        self.logs.setMaximumBlockCount(3000)
        self.logs.setStyleSheet("font-family: monospace; font-size: 9pt;")
        ll.addWidget(self.logs, 1)
        split.addWidget(low)
        root.addWidget(split, 1)
        self.relay = _Relay()
        self.relay.line.connect(self._append)
        mh = get_memory_handler()
        if mh:
            mh.add_listener(lambda line, lvl: self.relay.line.emit(line, lvl))
        self._reload_logs()

    def run(self, verify_models: bool, test_vmic: bool) -> None:
        if test_vmic and self.app.pipeline.running:
            QMessageBox.information(self, "Diagnostic", "Arrêtez la transformation avant le test du micro virtuel.")
            return
        self.b_run.setEnabled(False)
        self.b_run.setText("Diagnostic en cours…")
        run_async(
            lambda: DiagnosticService(self.app).run(verify_models, test_vmic),
            self._show,
            lambda e: (self._reset_btn(), QMessageBox.warning(self, "Diagnostic", error_text(e))),
        )

    def _reset_btn(self) -> None:
        self.b_run.setEnabled(True)
        self.b_run.setText("Lancer le diagnostic")

    def _show(self, rep) -> None:
        self._reset_btn()
        self.report = rep
        self.table.setRowCount(len(rep.checks))
        labels = {"ok": "✔ OK", "warn": "⚠ Attention", "error": "✖ Erreur", "info": "• Info"}
        colors = {"ok": self.c["ok"], "warn": self.c["warn"], "error": self.c["error"], "info": self.c["info"]}
        for i, ch in enumerate(rep.checks):
            self.table.setItem(i, 0, QTableWidgetItem(ch.name))
            it = QTableWidgetItem(labels[ch.status])
            it.setForeground(QColor(colors[ch.status]))
            self.table.setItem(i, 1, it)
            detail = ch.detail + (f"  → {ch.hint}" if ch.hint and ch.status in ("warn", "error") else "")
            self.table.setItem(i, 2, QTableWidgetItem(detail))
        self.table.resizeColumnsToContents()
        self.table.horizontalHeader().setSectionResizeMode(2, QHeaderView.Stretch)
        self.hw.setText("Matériel — " + " · ".join(f"{k} : {v}" for k, v in rep.hardware.items()))

    def bench(self) -> None:
        prof = self.app.current_profile
        if prof is None:
            QMessageBox.information(self, "Mesure", "Choisissez d'abord une voix.")
            return
        audio = self.ctrl.preview_source()
        if audio is None:
            return
        self.bench_label.setText(f"Mesure de « {prof.name} » sur 15 s d'audio…")

        def work():
            spec = self.app.voices.engine_spec(prof)
            eng = self.app.build_engine(spec)
            try:
                n = eng.block_frames
                sig = np.tile(audio, int(np.ceil(15 * 48000 / len(audio))))[: 15 * 48000]
                ts = []
                for i in range(0, len(sig) - n + 1, n):
                    t0 = time.perf_counter()
                    eng.process(sig[i : i + n])
                    ts.append(time.perf_counter() - t0)
                arr = np.array(ts) * 1000
                return (
                    eng.display_name,
                    n / 48,
                    float(np.percentile(arr, 50)),
                    float(np.percentile(arr, 95)),
                    eng.algorithmic_latency_s * 1000,
                )
            finally:
                eng.close()

        def done(r):
            name, block, p50, p95, alg = r
            ok = p95 < block
            self.bench_label.setText(
                f"{name} : calcul p50 {p50:.0f} ms, p95 {p95:.0f} ms pour des blocs de {block:.0f} ms → "
                f"{'temps réel tenu' if ok else 'TROP LENT pour le temps réel sur cette machine'} · "
                f"latence estimée ≈ {alg + p50 + self.app.config.audio.safety_ms + 30:.0f} ms"
            )

        run_async(work, done, lambda e: self.bench_label.setText("Mesure impossible : " + error_text(e)))

    def export(self) -> None:
        if self.report is None:
            QMessageBox.information(self, "Rapport", "Lancez d'abord le diagnostic.")
            return
        path, _ = QFileDialog.getSaveFileName(
            self, "Exporter le rapport", str(Path.home() / "voxshift-diagnostic.txt"), "Texte (*.txt);;JSON (*.json)"
        )
        if path:
            Path(path).write_text(
                self.report.to_json() if path.endswith(".json") else self.report.to_text(), encoding="utf-8"
            )
            self.ctrl.status(f"Rapport exporté : {path}")

    def audit(self) -> None:
        r = self.app.audit.verify()
        msg = (
            f"Registre intègre : {r.entries} entrée(s), aucune modification détectée."
            if r.ok
            else f"REGISTRE ALTÉRÉ à l'entrée {r.first_invalid} : {r.reason}."
        )
        box = QMessageBox(
            QMessageBox.Information if r.ok else QMessageBox.Critical,
            "Registre d'audit",
            msg + "\n\nExporter le registre en CSV ?",
            QMessageBox.Yes | QMessageBox.No,
            self,
        )
        if box.exec() == QMessageBox.Yes:
            path, _ = QFileDialog.getSaveFileName(
                self, "Exporter le registre", str(Path.home() / "registre_voxshift.csv"), "CSV (*.csv)"
            )
            if path:
                self.app.audit.export_csv(Path(path))
                self.ctrl.status(f"Registre exporté : {path}")

    def check_watermark(self) -> None:
        from voxshift.audio.audio_io import read_wav

        path, _ = QFileDialog.getOpenFileName(self, "Fichier à vérifier", str(Path.home()), "Audio WAV (*.wav)")
        if not path:
            return

        def work():
            x, sr = read_wav(Path(path), 48000)
            return self.app.watermarker().detect(x, sr)

        run_async(
            work,
            lambda d: QMessageBox.information(
                self,
                "Tatouage",
                (
                    "Fichier TATOUÉ : produit ou transformé par VoxShift"
                    if d.watermarked
                    else "Aucune marque VoxShift détectée"
                )
                + f"\n(probabilité {d.probability:.3f})",
            ),
            lambda e: QMessageBox.warning(self, "Tatouage", error_text(e)),
        )

    def _reload_logs(self) -> None:
        mh = get_memory_handler()
        self.logs.clear()
        if not mh:
            return
        lines = mh.errors() if self.only_err.isChecked() else list(mh.records)
        self.logs.setPlainText("\n".join(lines[-2000:]))

    def _append(self, line: str, level: int) -> None:
        if self.only_err.isChecked() and level < 30:
            return
        self.logs.appendPlainText(line)

    def on_event(self, ev: Event) -> None:
        pass
