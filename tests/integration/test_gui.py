"""Interface graphique hors écran : chaque écran se construit et ses actions principales fonctionnent."""

import os

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
pytestmark = pytest.mark.gui


@pytest.fixture
def window(home, qtbot, monkeypatch):
    from voxshift.app.application import VoxShiftApplication
    from voxshift.ui.main_window import MainWindow

    app = VoxShiftApplication()
    app.store.config.virtual_mic.remove_on_exit = False
    monkeypatch.setattr(app.devices, "start_watching", lambda: None)  # pas d'abonnement au serveur audio
    win = MainWindow(app)
    qtbot.addWidget(win)
    yield win
    app.perf.stop()


def test_all_pages_render(window, qtbot):
    names = [type(p).__name__ for p in window.pages]
    assert names == ["DashboardPage", "VoiceLibraryPage", "StudioPage", "SettingsPage", "DiagnosticsPage"]
    for i in range(len(names)):
        window.nav.setCurrentRow(i)
        assert window.stack.currentIndex() == i


def test_library_lists_voices_with_honest_badges(window):
    from PySide6.QtWidgets import QLabel

    page = window.pages[1]
    texts = [w.text() for w in page.list_host.findChildren(QLabel)]
    assert any(t == "IA" for t in texts) and any(t == "DSP" for t in texts)
    assert any("Féminin naturel" in t for t in texts)


def test_select_voice_from_library(window, qtbot):
    window.ctrl.select_voice("dsp-grave")
    qtbot.waitUntil(
        lambda: window.app.converter.spec is not None and window.app.converter.spec.profile_id == "dsp-grave",
        timeout=10000,
    )
    assert window.app.converter.engine.name == "dsp"


def test_studio_params_apply_live(window, qtbot):
    window.ctrl.select_voice("dsp-aigu")
    qtbot.waitUntil(lambda: window.app.converter.engine.name == "dsp", timeout=10000)
    studio = window.pages[2]
    studio.load_profile_params()
    studio.semitones.setValue(int(7 / 0.5))
    studio.apply_params()
    assert window.app.converter.engine.params["semitones"] == 7.0


def test_settings_save_writes_user_config(window, home):
    page = window.pages[3]
    page.in_gain.setValue(4.0)
    page.save()
    assert "input_gain_db: 4.0" in (home / "config/user.yaml").read_text()


def test_clone_dialog_refuses_without_consent(window, qtbot, monkeypatch):
    import numpy as np
    from PySide6.QtWidgets import QMessageBox

    from voxshift.ui.voice_library.clone_dialogs import CloneDialog

    warned = []
    monkeypatch.setattr(QMessageBox, "warning", lambda *a, **k: warned.append(a[2]))
    dlg = CloneDialog(window.app)
    qtbot.addWidget(dlg)
    dlg.name.setText("Frère")
    dlg.source.audio = np.zeros(48000 * 10, dtype=np.float32)
    dlg._create()  # case de consentement non cochée
    assert warned and "consentement" in warned[0].lower()
