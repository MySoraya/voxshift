"""Point d'entrée de l'interface graphique (`voxshift`)."""

from __future__ import annotations

import logging
import os
import signal
import sys


def main(argv: list[str] | None = None) -> int:
    from voxshift.core.console import configure_console
    from voxshift.core.logging import setup_logging
    from voxshift.core.paths import get_paths

    configure_console()
    paths = get_paths().ensure()
    setup_logging(paths.logs_dir, os.environ.get("VOXSHIFT_LOG", "INFO"))
    log = logging.getLogger("voxshift")

    # Wayland natif si disponible, sinon X11 (XWayland).
    if sys.platform.startswith("linux") and "QT_QPA_PLATFORM" not in os.environ and os.environ.get("WAYLAND_DISPLAY"):
        os.environ["QT_QPA_PLATFORM"] = "wayland;xcb"

    from PySide6.QtCore import QTimer
    from PySide6.QtWidgets import QApplication, QMessageBox

    from voxshift import APP_NAME
    from voxshift.app.application import VoxShiftApplication
    from voxshift.ui.main_window import MainWindow
    from voxshift.ui.theme import stylesheet

    qapp = QApplication(sys.argv if argv is None else argv)
    qapp.setApplicationName(APP_NAME)
    qapp.setDesktopFileName("voxshift")
    try:
        app = VoxShiftApplication(paths)
        app.claim_instance()
    except Exception as exc:  # erreur fatale de démarrage : on l'affiche
        log.exception("Démarrage impossible")
        QMessageBox.critical(None, APP_NAME, f"VoxShift ne peut pas démarrer :\n{exc}")
        return 1
    theme = app.config.ui.theme
    qapp.setStyleSheet(stylesheet(theme))
    win = MainWindow(app, theme)

    # Arrêt propre sur SIGTERM/SIGINT (scripts/stop.sh) : la boucle Qt doit laisser Python traiter le signal.
    def _quit(*_):
        log.info("Signal d'arrêt reçu")
        win.close()

    signal.signal(signal.SIGTERM, _quit)
    signal.signal(signal.SIGINT, _quit)
    # Raccourcis clavier (voxshift-cli control …) : SIGUSR1 = voix originale ↔ transformée,
    # SIGUSR2 = démarrer/arrêter le Mode appel. Exécutés dans la boucle Qt.
    if hasattr(signal, "SIGUSR1"):  # absent sous Windows
        signal.signal(signal.SIGUSR1, lambda *_: QTimer.singleShot(0, win.remote_toggle_bypass))
        signal.signal(signal.SIGUSR2, lambda *_: QTimer.singleShot(0, win.remote_toggle_call))
    tick = QTimer()
    tick.timeout.connect(lambda: None)
    tick.start(250)

    if app.config.ui.start_minimized:
        win.showMinimized()
    else:
        win.show()
    log.info("Interface démarrée (%s)", qapp.platformName())
    return qapp.exec()


if __name__ == "__main__":
    sys.exit(main())
