"""Icône de la barre système : actions rapides sans ouvrir la fenêtre."""

from __future__ import annotations

from PySide6.QtGui import QAction, QIcon
from PySide6.QtWidgets import QMenu, QSystemTrayIcon

from voxshift.core.events import Event, EventType


class VoxTray:
    def __init__(self, window):
        self.win = window
        self.app = window.app
        self.ctrl = window.ctrl
        self.icon = None
        if not QSystemTrayIcon.isSystemTrayAvailable():
            return  # GNOME sans extension d'indicateurs : pas d'icône (aucune erreur)
        self.icon = QSystemTrayIcon(QIcon.fromTheme("audio-input-microphone"), window)
        menu = QMenu()
        self.a_call = QAction("📞 Mode appel", menu)
        self.a_call.triggered.connect(lambda: self.ctrl.toggle_processing(call_mode=True))
        self.a_start = QAction("▶ Activer la transformation", menu)
        self.a_start.triggered.connect(lambda: self.ctrl.toggle_processing())
        self.a_bypass = QAction("Voix originale", menu)
        self.a_bypass.setCheckable(True)
        self.a_bypass.toggled.connect(self.ctrl.set_bypass)
        self.voices = menu.addMenu("Voix (temps réel)")
        for prof in self.app.voices.list():
            info = self.app.registry.get(prof.engine)
            if info and info.realtime and "temps-reel-cpu" in prof.tags:
                act = QAction(prof.name, self.voices)
                act.triggered.connect(lambda _=False, pid=prof.id: self.ctrl.select_voice(pid))
                self.voices.addAction(act)
        a_show = QAction("Afficher VoxShift", menu)
        a_show.triggered.connect(self._show)
        a_quit = QAction("Quitter (restaure l'audio)", menu)
        a_quit.triggered.connect(window.close)
        for a in (self.a_call, self.a_start, self.a_bypass):
            menu.addAction(a)
        menu.addSeparator()
        menu.addAction(a_show)
        menu.addAction(a_quit)
        self.menu = menu
        self.icon.setContextMenu(menu)
        self.icon.setToolTip("VoxShift — arrêté")
        self.icon.activated.connect(lambda reason: self._show() if reason == QSystemTrayIcon.Trigger else None)
        self.icon.show()

    def _show(self) -> None:
        self.win.showNormal()
        self.win.raise_()
        self.win.activateWindow()

    def on_event(self, ev: Event) -> None:
        if self.icon is None:
            return
        if ev.type == EventType.PIPELINE_STARTED:
            self.a_start.setText("■ Arrêter")
            self.a_call.setEnabled(False)
            self.icon.setToolTip("VoxShift — transformation ACTIVE")
        elif ev.type == EventType.PIPELINE_STOPPED:
            self.a_start.setText("▶ Activer la transformation")
            self.a_call.setEnabled(True)
            self.icon.setToolTip("VoxShift — arrêté")
        elif ev.type == EventType.BYPASS_CHANGED:
            self.a_bypass.blockSignals(True)
            self.a_bypass.setChecked(bool(ev.get("bypass")))
            self.a_bypass.blockSignals(False)
        elif ev.type == EventType.VOICE_SELECTED:
            self.icon.showMessage("VoxShift", f"Voix : {ev.get('name')}", QSystemTrayIcon.Information, 2500)
