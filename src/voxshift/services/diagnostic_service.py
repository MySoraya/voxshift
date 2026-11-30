"""Diagnostic : dépendances, serveur audio, micro virtuel, modèles, matériel.

Le rapport ne contient aucune donnée audio ni contenu de conversation.
"""

from __future__ import annotations

import importlib
import importlib.metadata
import json
import platform
import shutil
import subprocess
import sys
import time
from dataclasses import asdict, dataclass, field
from pathlib import Path

import psutil

from voxshift import __version__


@dataclass
class Check:
    name: str
    status: str  # ok | warn | error | info
    detail: str
    hint: str = ""


@dataclass
class DiagnosticReport:
    created_at: str
    checks: list[Check] = field(default_factory=list)
    hardware: dict = field(default_factory=dict)

    def add(self, name: str, status: str, detail: str, hint: str = "") -> None:
        self.checks.append(Check(name, status, detail, hint))

    @property
    def worst(self) -> str:
        order = {"ok": 0, "info": 0, "warn": 1, "error": 2}
        return max((c.status for c in self.checks), key=lambda s: order[s], default="ok")

    def to_text(self) -> str:
        icon = {"ok": "✔", "warn": "⚠", "error": "✖", "info": "•"}
        lines = [f"VoxShift {__version__} — rapport de diagnostic ({self.created_at})", ""]
        for c in self.checks:
            lines.append(f"{icon[c.status]} {c.name} : {c.detail}")
            if c.hint and c.status in ("warn", "error"):
                lines.append(f"    → {c.hint}")
        lines += ["", "Matériel :"]
        lines += [f"  {k} : {v}" for k, v in self.hardware.items()]
        return "\n".join(lines)

    def to_json(self) -> str:
        return json.dumps(
            {"created_at": self.created_at, "checks": [asdict(c) for c in self.checks], "hardware": self.hardware},
            ensure_ascii=False,
            indent=2,
        )


PY_DEPS = [
    ("numpy", True, "calcul"),
    ("scipy", True, "filtres et ré-échantillonnage"),
    ("yaml", True, "configuration"),
    ("psutil", True, "mesures CPU/RAM"),
    ("torch", True, "moteur IA RVC"),
    ("PySide6", True, "interface graphique"),
    ("onnxruntime", False, "inférence optimisée (optionnel)"),
    ("faiss", False, "index de recherche des modèles RVC personnels (optionnel)"),
]


class DiagnosticService:
    def __init__(self, app):
        self.app = app  # VoxShiftApplication

    def run(self, verify_models: bool = False, test_vmic_signal: bool = False) -> DiagnosticReport:
        rep = DiagnosticReport(time.strftime("%Y-%m-%d %H:%M:%S"))
        self._system(rep)
        self._python(rep)
        self._audio(rep, test_vmic_signal)
        self._models(rep, verify_models)
        self._engines(rep)
        self._voices(rep)
        return rep

    # ----------------------------------------------------------------- système
    def _system(self, rep: DiagnosticReport) -> None:
        osr = {}
        try:
            for line in Path("/etc/os-release").read_text(encoding="utf-8").splitlines():
                if "=" in line:
                    k, v = line.split("=", 1)
                    osr[k] = v.strip('"')
        except OSError:
            pass
        distro = osr.get("PRETTY_NAME", platform.platform())
        rep.add(
            "Système",
            "ok" if osr.get("ID") == "ubuntu" else "warn",
            distro,
            "VoxShift est testé sur Ubuntu 24.04 ; d'autres distributions avec PipeWire devraient fonctionner.",
        )
        from voxshift.voice_engine.inference import detect_hardware

        hw = detect_hardware()
        cpu_name = ""
        try:
            for line in Path("/proc/cpuinfo").read_text(encoding="utf-8").splitlines():
                if line.startswith("model name"):
                    cpu_name = line.split(":", 1)[1].strip()
                    break
        except OSError:
            pass
        vm = psutil.virtual_memory()
        rep.hardware = {
            "Processeur": cpu_name,
            "Cœurs / threads": f"{hw.physical_cores} / {hw.cpu_threads}",
            "Jeux d'instructions": ", ".join(hw.cpu_flags),
            "RAM totale / disponible": f"{vm.total / 1e9:.1f} Go / {vm.available / 1e9:.1f} Go",
            "GPU CUDA": hw.cuda_device or "aucun",
            "nvidia-smi": hw.nvidia_smi or "absent",
            "PyTorch": hw.torch_version or "absent",
            "ONNX Runtime": ", ".join(hw.onnxruntime_providers) or "absent",
            "Session graphique": f"{_env('XDG_SESSION_TYPE')} ({_env('XDG_CURRENT_DESKTOP')})",
        }
        gpu_detail = hw.cuda_device or "aucun GPU NVIDIA/CUDA : inférence sur CPU"
        rep.add(
            "Accélération IA",
            "ok" if hw.cuda_available else "info",
            gpu_detail,
            "Le mode distant permet d'utiliser plus tard un serveur GPU.",
        )
        if vm.available < 1.5e9:
            rep.add(
                "Mémoire",
                "warn",
                f"{vm.available / 1e9:.1f} Go disponibles",
                "Fermez des applications : le moteur IA utilise ~1 Go.",
            )

    def _python(self, rep: DiagnosticReport) -> None:
        v = sys.version_info
        rep.add("Python", "ok" if v >= (3, 10) else "error", platform.python_version(), "Python ≥ 3.10 requis.")
        for mod, required, role in PY_DEPS:
            try:
                m = importlib.import_module(mod)
                ver = getattr(m, "__version__", "")
                rep.add(f"Dépendance {mod}", "ok", f"{ver} ({role})")
            except Exception as exc:
                rep.add(
                    f"Dépendance {mod}",
                    "error" if required else "info",
                    f"absente ({role})" if isinstance(exc, ImportError) else f"erreur : {exc}",
                    "Relancez ./scripts/install.sh" if required else "",
                )

    # ------------------------------------------------------------------- audio
    def _audio(self, rep: DiagnosticReport, test_signal: bool) -> None:
        from voxshift.audio import pulse_simple

        ds = self.app.devices
        if getattr(ds, "windows", False):
            try:
                import sounddevice as sd

                rep.add("sounddevice / PortAudio", "ok", sd.get_portaudio_version()[1])
            except Exception as exc:
                rep.add("sounddevice / PortAudio", "error", str(exc), "Relancez scripts\\install.ps1")
            st = ds.vmic_status()
            rep.add(
                "Câble virtuel VB-CABLE",
                "ok" if st and st.exists else "error",
                st.detail if st and st.exists else "non installé",
                "Installez VB-CABLE : https://vb-audio.com/Cable/",
            )
            ins = ds.inputs()
            rep.add("Microphones", "ok" if ins else "error", ", ".join(d.description for d in ins) or "aucun")
            return
        for tool in ("pactl", "pw-cli", "wpctl"):
            rep.add(
                f"Outil {tool}",
                "ok" if shutil.which(tool) else ("error" if tool == "pactl" else "info"),
                shutil.which(tool) or "absent",
                "sudo apt install pulseaudio-utils" if tool == "pactl" else "",
            )
        rep.add(
            "libpulse-simple",
            "ok" if pulse_simple.available() else "error",
            "chargée" if pulse_simple.available() else "introuvable",
            "sudo apt install libpulse0",
        )
        for unit in ("pipewire", "pipewire-pulse", "wireplumber"):
            state = _systemctl_user(unit)
            if state:
                rep.add(
                    f"Service {unit}", "ok" if state == "active" else "warn", state, f"systemctl --user restart {unit}"
                )
        server = ds.server()
        if server is None:
            rep.add(
                "Serveur audio", "error", "injoignable", "systemctl --user restart pipewire pipewire-pulse wireplumber"
            )
            return
        rep.add("Serveur audio", "ok", f"{server.name} {server.version}")
        ins = ds.inputs()
        rep.add(
            "Microphones",
            "ok" if ins else "error",
            ", ".join(d.description for d in ins) or "aucun",
            "Branchez un micro ou vérifiez les réglages Son de GNOME.",
        )
        try:
            cur = ds.current_input()
            rep.add("Micro utilisé", "ok", cur.description)
        except Exception as exc:
            rep.add("Micro utilisé", "error", str(exc))
        outs = ds.outputs()
        rep.add("Sorties", "ok" if outs else "warn", ", ".join(d.description for d in outs) or "aucune")
        st = ds.vmic_status()
        if st is None:
            rep.add("Micro virtuel", "error", "état inconnu")
        elif st.exists:
            detail = f"présent ({st.source_state or 'état inconnu'})" + (" — micro par défaut" if st.is_default else "")
            rep.add("Micro virtuel", "ok", detail)
            if test_signal:
                ok, msg = ds.verify_vmic()
                rep.add(
                    "Transmission du micro virtuel",
                    "ok" if ok else "error",
                    msg,
                    "Supprimez puis recréez le micro virtuel (Paramètres).",
                )
        else:
            rep.add("Micro virtuel", "info", "absent (créé au démarrage du traitement)")

    # ------------------------------------------------------------------ modèles
    def _models(self, rep: DiagnosticReport, verify: bool) -> None:
        for s in self.app.models.all_status(verify=verify):
            e = s.entry
            if s.installed and s.verified is not False:
                detail = f"installé{' et vérifié (SHA-256)' if s.verified else ''} — licence {e.license}"
                rep.add(f"Modèle {e.id}", "ok", detail)
            elif s.verified is False:
                rep.add(f"Modèle {e.id}", "error", s.problem, "Supprimez le fichier puis retéléchargez-le.")
            else:
                rep.add(
                    f"Modèle {e.id}",
                    "warn" if e.required else "info",
                    f"non téléchargé ({e.total_size / 1e6:.0f} Mo)",
                    "./scripts/start.sh --download-models ou bouton « Télécharger » ici.",
                )

    def _engines(self, rep: DiagnosticReport) -> None:
        for info in self.app.registry.all():
            av = info.availability()
            kind = "IA" if info.is_ai else "non-IA"
            rep.add(
                f"Moteur {info.display_name}",
                "ok" if av.available else "warn",
                f"{kind} — {'disponible' if av.available else av.reason}",
            )
        conv = self.app.converter
        if conv.fallback_reason:
            rep.add("Repli moteur", "warn", conv.fallback_reason)
        if conv.last_error:
            rep.add("Dernière erreur moteur", "warn", conv.last_error)

    def _voices(self, rep: DiagnosticReport) -> None:
        vs = self.app.voices
        rep.add("Bibliothèque vocale", "ok", f"{len(vs.profiles)} voix")
        for e in vs.errors:
            rep.add("Profil invalide", "warn", e)


def _env(name: str) -> str:
    import os

    return os.environ.get(name, "?")


def _systemctl_user(unit: str) -> str:
    if not shutil.which("systemctl"):
        return ""
    try:
        return subprocess.run(
            ["systemctl", "--user", "is-active", unit], capture_output=True, text=True, timeout=3
        ).stdout.strip()
    except Exception:
        return ""


def package_versions() -> dict[str, str]:
    out = {}
    for name in ("numpy", "scipy", "torch", "PySide6", "PyYAML", "psutil", "onnxruntime", "faiss-cpu"):
        try:
            out[name] = importlib.metadata.version(name)
        except importlib.metadata.PackageNotFoundError:
            out[name] = "absent"
    return out
