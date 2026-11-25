"""Détection des périphériques et micro virtuel avec un faux serveur pactl (aucun effet sur le système)."""

import pytest

from voxshift.audio.devices import DeviceManager
from voxshift.audio.pactl import parse_list
from voxshift.audio.virtual_microphone import VirtualMicrophone
from voxshift.core.exceptions import AudioBackendError, DeviceNotFoundError, VirtualMicrophoneError

SOURCES_TXT = """Source #52
\tState: SUSPENDED
\tName: alsa_output.pci.analog-stereo.monitor
\tDescription: Monitor of Contrôleur Stéréo analogique
\tSample Specification: s32le 2ch 48000Hz
\tMonitor of Sink: alsa_output.pci.analog-stereo
\tProperties:
\t\tdevice.class = "monitor"
\t\tdevice.api = "alsa"
Source #53
\tState: RUNNING
\tName: alsa_input.pci.analog-stereo
\tDescription: Micro interne Stéréo analogique
\tSample Specification: s32le 2ch 48000Hz
\tMonitor of Sink: n/a
\tProperties:
\t\tdevice.class = "sound"
\t\tdevice.api = "alsa"
\tPorts:
\t\tanalog-input-internal-mic: Microphone interne (type: Mic, priority: 8900)
\tActive Port: analog-input-internal-mic
Source #60
\tState: IDLE
\tName: bluez_input.AA_BB
\tDescription: Casque BT
\tMonitor of Sink: n/a
\tProperties:
\t\tdevice.api = "bluez5"
"""


def test_parse_pactl_text_keeps_utf8_and_properties():
    items = parse_list(SOURCES_TXT)
    assert [i["index"] for i in items] == [52, 53, 60]
    assert items[1]["description"] == "Micro interne Stéréo analogique"
    assert items[1]["properties"]["device.class"] == "sound"
    assert items[1]["active_port"] == "analog-input-internal-mic"
    assert "analog-input-internal-mic" in items[1]["ports"]
    assert items[0]["monitor_of_sink"] == "alsa_output.pci.analog-stereo"


class FakePactl:
    """Simule un serveur PulseAudio : modules chargés → périphériques créés."""

    available = True

    def __init__(self, fail_module: str | None = None, hijack_default: bool = False):
        self.base_sources = parse_list(SOURCES_TXT)
        self.base_sinks = [
            {
                "kind": "sink",
                "index": 52,
                "name": "alsa_output.pci.analog-stereo",
                "description": "Haut-parleurs",
                "properties": {},
                "ports": {},
            }
        ]
        self.mods: dict[int, tuple[str, str]] = {}
        self.next_id = 500
        self.def_source = "alsa_input.pci.analog-stereo"
        self.def_sink = "alsa_output.pci.analog-stereo"
        self.fail_module = fail_module
        self.hijack = hijack_default
        self.calls: list[tuple] = []

    def _args(self, name):
        return [a for n, a in self.mods.values() if n == name]

    def sources(self):
        out = list(self.base_sources)
        for a in self._args("module-null-sink"):
            sn = a.split("sink_name=")[1].split()[0]
            out.append(
                {
                    "kind": "source",
                    "index": 900,
                    "name": f"{sn}.monitor",
                    "description": "mon",
                    "monitor_of_sink": sn,
                    "properties": {"device.class": "monitor"},
                    "ports": {},
                }
            )
        for a in self._args("module-remap-source"):
            sn = a.split("source_name=")[1].split()[0]
            out.append(
                {
                    "kind": "source",
                    "index": 901,
                    "name": sn,
                    "description": "VoxShift Microphone",
                    "state": "IDLE",
                    "monitor_of_sink": "n/a",
                    "properties": {},
                    "ports": {},
                }
            )
        return out

    def sinks(self):
        out = list(self.base_sinks)
        for a in self._args("module-null-sink"):
            out.append(
                {
                    "kind": "sink",
                    "index": 902,
                    "name": a.split("sink_name=")[1].split()[0],
                    "description": "x",
                    "properties": {},
                    "ports": {},
                }
            )
        return out

    def modules(self):
        return [{"index": i, "name": n, "argument": a} for i, (n, a) in self.mods.items()]

    modules_short = modules

    def load_module(self, name, *args):
        self.calls.append(("load", name, args))
        if name == self.fail_module:
            raise AudioBackendError("refusé")
        self.next_id += 1
        self.mods[self.next_id] = (name, " ".join(args))
        if self.hijack and name == "module-null-sink":
            self.def_sink = "voxshift_sink"
        return self.next_id

    def unload_module(self, mid):
        self.calls.append(("unload", mid))
        self.mods.pop(int(mid), None)

    def default_source(self):
        return self.def_source

    def default_sink(self):
        return self.def_sink

    def set_default_source(self, n):
        self.def_source = n

    def set_default_sink(self, n):
        self.def_sink = n

    def server_info(self):
        return {
            "Server Name": "PulseAudio (on PipeWire 1.0.5)",
            "Server Version": "15.0.0",
            "Default Source": self.def_source,
            "Default Sink": self.def_sink,
        }


def test_device_detection_filters_monitors_and_voxshift():
    fp = FakePactl()
    dm = DeviceManager(fp)
    names = [d.name for d in dm.inputs()]
    assert names == ["alsa_input.pci.analog-stereo", "bluez_input.AA_BB"]
    assert dm.inputs()[0].is_default
    assert dm.inputs()[1].is_bluetooth
    assert dm.server_info().is_pipewire
    assert dm.resolve_input("absent").name == "alsa_input.pci.analog-stereo"  # repli sur défaut
    with pytest.raises(DeviceNotFoundError):
        dm.find("absent", "input")


def test_vmic_create_is_idempotent_and_remove_restores(tmp_path):
    fp = FakePactl()
    vm = VirtualMicrophone(tmp_path / "state.json", fp)
    st = vm.create()
    assert st.exists and not st.is_default
    loads = [c for c in fp.calls if c[0] == "load"]
    assert [c[1] for c in loads] == ["module-null-sink", "module-remap-source"]
    assert any("master=voxshift_sink.monitor" in a for a in loads[1][2])
    assert any("VoxShift Microphone" in a for a in loads[1][2])
    # toute la liste de propriétés est entre guillemets doubles (sinon coupée au premier espace)
    assert any(a.startswith('source_properties="') and a.endswith('"') for a in loads[1][2])
    assert any(a.startswith('sink_properties="') and a.endswith('"') for a in loads[0][2])
    vm.create()  # idempotent
    assert len([c for c in fp.calls if c[0] == "load"]) == 2
    # dans DeviceManager, le micro VoxShift n'est jamais proposé comme source physique
    assert "voxshift_mic" not in [d.name for d in DeviceManager(fp).inputs()]
    vm.remove()
    assert not fp.mods and not (tmp_path / "state.json").exists()
    assert fp.def_source == "alsa_input.pci.analog-stereo"


def test_vmic_default_is_restored(tmp_path):
    fp = FakePactl()
    vm = VirtualMicrophone(tmp_path / "s.json", fp)
    vm.create(make_default=True)
    assert fp.def_source == "voxshift_mic"
    vm.remove()
    assert fp.def_source == "alsa_input.pci.analog-stereo"


def test_vmic_undoes_hijacked_default_sink(tmp_path):
    fp = FakePactl(hijack_default=True)
    VirtualMicrophone(tmp_path / "s.json", fp).create()
    assert fp.def_sink == "alsa_output.pci.analog-stereo"


def test_vmic_rollback_on_failure(tmp_path):
    fp = FakePactl(fail_module="module-remap-source")
    vm = VirtualMicrophone(tmp_path / "s.json", fp)
    with pytest.raises(VirtualMicrophoneError):
        vm.create()
    assert not fp.mods  # le null-sink a été déchargé


def test_vmic_cleans_orphan_modules(tmp_path):
    fp = FakePactl()
    fp.load_module("module-null-sink", "sink_name=voxshift_sink")  # reste d'un plantage
    VirtualMicrophone(tmp_path / "s.json", fp).remove()
    assert not fp.mods


def test_capture_moved_onto_virtual_mic_is_put_back(home):
    """Régression constatée sur PipeWire réel : le système déplace la capture vers voxshift_mic (boucle)."""
    from voxshift.app.config import VoxShiftConfig
    from voxshift.core.events import EventBus
    from voxshift.core.paths import get_paths
    from voxshift.services.device_service import DeviceService

    fp = FakePactl()
    VirtualMicrophone(home / "s.json", fp).create()
    fp.base_sources.append(
        {
            "kind": "source",
            "index": 901,
            "name": "voxshift_mic",
            "monitor_of_sink": "n/a",
            "properties": {},
            "ports": {},
        }
    )
    moved = []
    fp.source_outputs = lambda: [
        {"index": 77, "source": "901", "properties": {"media.name": "VoxShift — micro"}},
        {"index": 78, "source": "901", "properties": {"media.name": "Chrome"}},
    ]
    fp.move_source_output = lambda i, name: moved.append((i, name))
    ds = DeviceService(get_paths(), EventBus(), lambda: VoxShiftConfig(), pactl=fp)
    assert ds.enforce_capture_routing() is True
    assert moved == [(77, "alsa_input.pci.analog-stereo")]  # seule la capture de VoxShift est corrigée, pas Chrome


def test_call_mode_sets_and_restores_default_mic(tmp_path):
    fp = FakePactl()
    vm = VirtualMicrophone(tmp_path / "s.json", fp)
    vm.create(make_default=True)  # « Mode appel »
    assert fp.def_source == "voxshift_mic"
    vm.unset_default()  # arrêt du Mode appel
    assert fp.def_source == "alsa_input.pci.analog-stereo"
    assert vm.status().exists  # le micro virtuel reste disponible
