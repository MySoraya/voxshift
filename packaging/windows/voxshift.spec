# Recette PyInstaller : dossier dist/VoxShift avec VoxShift.exe (interface) et voxshift-cli.exe (console).
# Lancer depuis la racine du dépôt :  pyinstaller packaging/windows/voxshift.spec --noconfirm
import os

from PyInstaller.utils.hooks import collect_data_files, collect_submodules

ROOT = os.path.abspath(os.path.join(SPECPATH, "..", ".."))
datas = [(os.path.join(ROOT, "config"), "config"), (os.path.join(ROOT, "assets"), "assets")]
datas += collect_data_files("voxshift") + collect_data_files("audioseal")
hidden = collect_submodules("voxshift") + ["sounddevice", "_sounddevice_data"]
excludes = ["tkinter", "matplotlib", "IPython", "pytest"]


def analysis(script):
    return Analysis([os.path.join(SPECPATH, script)], pathex=[os.path.join(ROOT, "src")], datas=datas,
                    hiddenimports=hidden, excludes=excludes, noarchive=False)


gui, cli = analysis("launch_gui.py"), analysis("launch_cli.py")
icon = os.path.join(SPECPATH, "voxshift.ico")
gui_exe = EXE(PYZ(gui.pure), gui.scripts, [], exclude_binaries=True, name="VoxShift", console=False, icon=icon)
cli_exe = EXE(PYZ(cli.pure), cli.scripts, [], exclude_binaries=True, name="voxshift-cli", console=True, icon=icon)
COLLECT(gui_exe, gui.binaries, gui.datas, cli_exe, cli.binaries, cli.datas, name="VoxShift", upx=False)
