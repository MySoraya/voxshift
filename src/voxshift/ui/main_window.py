"""Fenêtre principale et contrôleur de l'interface."""

from __future__ import annotations

import logging
from typing import ClassVar

import numpy as np
from PySide6.QtCore import QTimer
from PySide6.QtWidgets import (
    QHBoxLayout,
    QLabel,
    QListWidget,
    QMainWindow,
    QMessageBox,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)

from voxshift import APP_NAME, __version__
from voxshift.core.events import Event, EventType
from voxshift.core.exceptions import VoxShiftError
from voxshift.ui.common import AudioPlayer, Banner, QtEventBridge, error_text, run_async
from voxshift.ui.dashboard.page import DashboardPage
from voxshift.ui.diagnostics.page import DiagnosticsPage
from voxshift.ui.settings.page import SettingsPage
from voxshift.ui.studio.page import StudioPage
from voxshift.ui.voice_library.page import VoiceLibraryPage

log = logging.getLogger(__name__)


class MainController:
    """Logique d'interface partagée par les pages."""

    def __init__(self, app, window: MainWindow):
        self.app = app
        self.win = window
        self.player = AudioPlayer()
        self.studio_sample: np.ndarray | None = None
        self.activation_confirmed = False
        self._demo: np.ndarray | None = None

    def status(self, text: str, ms: int = 6000) -> None:
        self.win.statusBar().showMessage(text, ms)

    # ------------------------------------------------------------- traitement
    def toggle_processing(self, call_mode: bool = False) -> None:
        if self.app.pipeline.running:
            run_async(self.app.stop_processing, lambda _: self.status("Transformation arrêtée"))
            return
        cfg = self.app.config
        if cfg.privacy.show_activation_warning and not self.activation_confirmed:
            r = QMessageBox.question(
                self.win,
                "Activer la transformation vocale",
                "Votre micro va être capturé et la voix transformée sera envoyée au micro virtuel "
                f"« {cfg.virtual_mic.description} ».\n\nN'utilisez pas VoxShift pour vous faire passer pour une autre "
                "personne ni pour tromper votre interlocuteur. Continuer ?",
            )
            if r != QMessageBox.Yes:
                return
            self.activation_confirmed = True
        self.status("Démarrage…")
        done_msg = (
            "Mode appel actif : rechargez WhatsApp Web (F5) puis appelez — Chrome utilise VoxShift automatiquement"
            if call_mode
            else "Transformation active"
        )
        run_async(
            lambda: self.app.start_processing(call_mode=call_mode),
            lambda _: self.status(done_msg, 15000),
            lambda e: QMessageBox.warning(self.win, "Démarrage impossible", error_text(e)),
        )

    def set_bypass(self, on: bool) -> None:
        self.app.pipeline.set_bypass(on)

    def select_voice(self, profile_id: str, quiet: bool = False) -> None:
        try:
            prof = self.app.select_voice(profile_id)
            if not quiet:
                self.status(f"Chargement de la voix « {prof.name} »…")
        except VoxShiftError as exc:
            QMessageBox.warning(self.win, "Voix", exc.user_message())

    # ------------------------------------------------------------------ audio
    def preview_source(self) -> np.ndarray | None:
        if self.studio_sample is not None and self.studio_sample.size:
            return self.studio_sample
        if self._demo is None:
            from voxshift.audio.audio_io import read_wav

            files = sorted(self.app.paths.samples_dir.glob("*.wav"))
            if not files:
                QMessageBox.information(
                    self.win, "Préécoute", "Aucun extrait de démonstration : enregistrez votre voix dans le Studio."
                )
                return None
            self._demo, _ = read_wav(files[0], 48000)
        return self._demo

    def play(self, audio: np.ndarray, on_end=None) -> None:
        try:
            dev = self.app.devices.current_monitor_output().name
        except Exception:
            dev = None
        self.player.play(audio, dev, 48000, on_end)


class MainWindow(QMainWindow):
    PAGES: ClassVar = [
        ("Tableau de bord", DashboardPage),
        ("Bibliothèque vocale", VoiceLibraryPage),
        ("Studio vocal", StudioPage),
        ("Paramètres", SettingsPage),
        ("Diagnostic", DiagnosticsPage),
    ]

    def __init__(self, app, theme: str = "dark"):
        super().__init__()
        self.app = app
        self.setWindowTitle(f"{APP_NAME} {__version__}")
        self.resize(1280, 820)
        self.ctrl = MainController(app, self)
        central = QWidget()
        central.setObjectName("root")
        self.setCentralWidget(central)
        h = QHBoxLayout(central)
        h.setContentsMargins(0, 0, 0, 0)
        h.setSpacing(0)
        side = QVBoxLayout()
        side.setContentsMargins(0, 0, 0, 0)
        brand = QLabel(f"  🎙 {APP_NAME}")
        brand.setStyleSheet("font-size: 16pt; font-weight: 800; padding: 18px 10px;")
        self.nav = QListWidget()
        self.nav.setObjectName("nav")
        self.nav.setFixedWidth(220)
        side_w = QWidget()
        side_w.setLayout(side)
        side.addWidget(brand)
        side.addWidget(self.nav, 1)
        h.addWidget(side_w)
        right = QVBoxLayout()
        right.setContentsMargins(16, 12, 16, 0)
        self.banner = Banner()
        self.fallback_banner = Banner()
        right.addWidget(self.banner)
        right.addWidget(self.fallback_banner)
        self.stack = QStackedWidget()
        right.addWidget(self.stack, 1)
        h.addLayout(right, 1)
        self.pages = []
        for title, cls in self.PAGES:
            page = cls(self.ctrl, theme)
            self.pages.append(page)
            self.stack.addWidget(page)
            self.nav.addItem(title)
        self.nav.currentRowChanged.connect(self.stack.setCurrentIndex)
        self.nav.setCurrentRow(0)
        self.bridge = QtEventBridge(app.bus)
        self.bridge.event.connect(self.on_event)
        app.perf.add_listener(lambda s: app.bus.publish(EventType.PERFORMANCE, sample=s))
        app.perf.start()
        app.devices.start_watching()
        from voxshift.ui.tray import VoxTray

        self.tray = VoxTray(self)
        self.statusBar().showMessage("Prêt")
        QTimer.singleShot(100, self._initial_voice)

    def _initial_voice(self) -> None:
        cfg = self.app.config
        try:
            prof = self.app.voices.get(cfg.engine.default_profile)
            ok, why = self.app.voices.model_available(prof)
            if not ok:
                self.statusBar().showMessage(f"Voix par défaut indisponible ({why}) — voir Bibliothèque > Modèles IA")
                return
            self.ctrl.select_voice(prof.id, quiet=True)
        except VoxShiftError as exc:
            log.warning("Voix par défaut : %s", exc.message)

    # ---------------------------------------------------------------- évènements
    def on_event(self, ev: Event) -> None:
        t = ev.type
        if t == EventType.PIPELINE_STARTED or (t == EventType.BYPASS_CHANGED and not ev.get("bypass")):
            if self.app.pipeline.running:
                desc = self.app.config.virtual_mic.description
                self.banner.show_message(
                    f"⚠ TRANSFORMATION VOCALE ACTIVE — les applications utilisant « {desc} » "
                    "entendent la voix transformée.",
                    "active",
                )
        elif t == EventType.BYPASS_CHANGED and ev.get("bypass"):
            self.banner.show_message("Voix originale transmise (transformation en pause).", "warn")
        elif t == EventType.PIPELINE_STOPPED:
            self.banner.hide()
        elif t == EventType.ENGINE_FALLBACK:
            self.fallback_banner.show_message(
                f"Repli sur « {ev.get('display_name')} » (non-IA) : {ev.get('reason')}. "
                "Réduisez le contexte ou augmentez le bloc dans Paramètres, ou utilisez le mode distant.",
                "warn",
            )
        elif t == EventType.ENGINE_READY:
            self.fallback_banner.hide()
            self.statusBar().showMessage(
                f"Voix prête : {ev.get('display_name')} (chargée en {ev.get('load_s', 0):.1f} s)", 6000
            )
        elif t == EventType.ENGINE_ERROR:
            self.statusBar().showMessage(f"Erreur moteur : {ev.get('message')}", 10000)
        elif t == EventType.DEVICE_LOST:
            self.fallback_banner.show_message(
                f"Périphérique {'d entrée' if ev.get('kind') == 'input' else 'de sortie'} perdu : "
                f"{ev.get('message')} — reconnexion en cours…",
                "warn",
            )
        elif t == EventType.DEVICE_RECOVERED:
            self.fallback_banner.hide()
        try:
            self.tray.on_event(ev)
        except Exception:
            log.exception("Icône de barre système")
        for p in self.pages:
            try:
                p.on_event(ev)
            except Exception:
                log.exception("Mise à jour de page")

    # ------------------------------------------------- commandes externes
    def remote_toggle_bypass(self) -> None:
        if self.app.pipeline.running:
            self.ctrl.set_bypass(not self.app.pipeline.bypass)

    def remote_toggle_call(self) -> None:
        if self.app.pipeline.running:
            self.ctrl.toggle_processing()
        else:
            self.ctrl.activation_confirmed = True  # l'utilisateur a déclenché lui-même l'action par son raccourci
            self.ctrl.toggle_processing(call_mode=True)

    def closeEvent(self, event) -> None:
        self.ctrl.player.stop()
        self.bridge.close()
        self.app.shutdown()
        event.accept()
