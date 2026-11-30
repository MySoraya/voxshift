"""Le fichier pid ne doit jamais faire viser un programme sans rapport avec VoxShift."""

import subprocess
import sys

import pytest

from voxshift.core import instance


@pytest.fixture
def other_program():
    proc = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(60)"])
    yield proc
    proc.kill()
    proc.wait()


def test_reused_pid_is_not_mistaken_for_voxshift(tmp_path, other_program):
    pid_file = tmp_path / "voxshift.pid"
    pid_file.write_text(str(other_program.pid))
    assert instance.running_pid(pid_file) is None


def test_stop_command_never_kills_another_program(home, other_program):
    from voxshift.app.cli import main

    run = home / "run"
    run.mkdir(exist_ok=True)
    (run / "voxshift.pid").write_text(str(other_program.pid))
    assert main(["stop"]) == 0
    assert other_program.poll() is None  # l'autre programme est toujours vivant
    assert not (run / "voxshift.pid").exists()


def test_running_voxshift_is_recognised(tmp_path, monkeypatch):
    class FakeProcess:
        def __init__(self, pid):
            pass

        def cmdline(self):
            return self.line

    monkeypatch.setattr(instance.psutil, "Process", FakeProcess)
    for line in (
        ["/x/.venv/bin/python3", "/x/.venv/bin/voxshift"],
        ["/x/.venv/bin/python3", "/x/.venv/bin/voxshift-cli", "run"],
        ["python", "-m", "voxshift"],
        [r"C:\Users\a\AppData\Local\Programs\VoxShift\VoxShift.exe"],
    ):
        FakeProcess.line = line
        assert instance.is_voxshift(1), line
    FakeProcess.line = ["/usr/bin/gedit", "/home/a/Projects/voxshift/README.md"]
    assert not instance.is_voxshift(1)


def test_one_shot_command_keeps_the_running_instance_pid(home):
    from voxshift.app.cli import main

    run = home / "run"
    run.mkdir(exist_ok=True)
    (run / "voxshift.pid").write_text("424242")
    assert main(["voices"]) == 0
    assert (run / "voxshift.pid").read_text() == "424242"
