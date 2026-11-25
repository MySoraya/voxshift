"""Micro virtuel VoxShift.

Mécanisme (compatible PipeWire *et* PulseAudio) :

    [pipeline VoxShift] ──lecture──▶ voxshift_sink (module-null-sink)
                                         │ .monitor
                                         ▼
                         voxshift_mic (module-remap-source)  ◀── Chrome / WhatsApp Web

* ``voxshift_sink`` est une sortie « factice » : VoxShift y écrit la voix
  transformée. Rien n'est envoyé aux haut-parleurs.
* ``voxshift_mic`` est une vraie *source* (pas un « monitor ») : Chrome
  l'affiche dans la liste des micros sous le nom « VoxShift Microphone ».

Les modules sont chargés dynamiquement (non persistants) : ils disparaissent
au redémarrage de PipeWire ou de la session. VoxShift mémorise ce qu'il a
créé et les périphériques par défaut d'avant dans ``run/vmic_state.json``
pour pouvoir tout restaurer, y compris après un plantage.
"""

from __future__ import annotations

import contextlib
import json
import logging
import threading
import time
from dataclasses import asdict, dataclass, field
from pathlib import Path

import numpy as np

from voxshift.audio.pactl import Pactl
from voxshift.core.exceptions import AudioBackendError, VirtualMicrophoneError

log = logging.getLogger(__name__)


@dataclass
class VirtualMicState:
    sink_module: int | None = None
    source_module: int | None = None
    previous_default_source: str | None = None
    previous_default_sink: str | None = None
    made_default: bool = False
    created_at: float = 0.0


@dataclass
class VirtualMicStatus:
    exists: bool
    sink_exists: bool
    source_exists: bool
    is_default: bool
    source_state: str = ""
    owned: bool = False
    verified: bool | None = None
    detail: str = ""
    consumers: list[str] = field(default_factory=list)


def _clean(text: str) -> str:
    """Retire les guillemets d'un libellé (ils casseraient la syntaxe des propriétés)."""
    return text.replace("'", " ").replace('"', " ").strip() or "VoxShift Microphone"


class VirtualMicrophone:
    def __init__(
        self,
        state_file: Path,
        pactl: Pactl | None = None,
        sink_name: str = "voxshift_sink",
        source_name: str = "voxshift_mic",
        description: str = "VoxShift Microphone",
        sample_rate: int = 48000,
        channels: int = 1,
    ):
        self.pactl = pactl or Pactl()
        self.state_file = Path(state_file)
        self.sink_name = sink_name
        self.source_name = source_name
        self.description = description
        self.sample_rate = sample_rate
        self.channels = channels
        self._lock = threading.RLock()

    # ------------------------------------------------------------------ état
    def _load_state(self) -> VirtualMicState:
        try:
            return VirtualMicState(**json.loads(self.state_file.read_text(encoding="utf-8")))
        except (OSError, ValueError, TypeError):
            return VirtualMicState()

    def _save_state(self, st: VirtualMicState) -> None:
        self.state_file.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.state_file.with_suffix(".tmp")
        tmp.write_text(json.dumps(asdict(st), indent=2), encoding="utf-8")
        tmp.replace(self.state_file)

    def _our_modules(self) -> list[dict]:
        mods = []
        lister = getattr(self.pactl, "modules_short", self.pactl.modules)  # liste courte : plus robuste
        for m in lister():
            arg = m.get("argument", "") or ""
            if m.get("name") in ("module-null-sink", "module-remap-source") and (
                f"sink_name={self.sink_name}" in arg or f"source_name={self.source_name}" in arg
            ):
                mods.append(m)
        return mods

    def status(self) -> VirtualMicStatus:
        with self._lock:
            sinks = {s["name"]: s for s in self.pactl.sinks()}
            sources = {s["name"]: s for s in self.pactl.sources()}
            src = sources.get(self.source_name)
            try:
                default = self.pactl.default_source()
            except AudioBackendError:
                default = ""
            st = self._load_state()
            return VirtualMicStatus(
                exists=self.sink_name in sinks and src is not None,
                sink_exists=self.sink_name in sinks,
                source_exists=src is not None,
                is_default=default == self.source_name,
                source_state=(src or {}).get("state", ""),
                owned=bool(st.sink_module or st.source_module),
            )

    # ------------------------------------------------------------- création
    def create(self, make_default: bool = False) -> VirtualMicStatus:
        """Crée (ou réutilise) le micro virtuel. Idempotent."""
        with self._lock:
            current = self.status()
            st = self._load_state()
            if current.exists:
                log.info("Micro virtuel déjà présent : réutilisation")
            else:
                # Nettoyage d'éventuels restes partiels
                for m in self._our_modules():
                    self.pactl.unload_module(int(m["index"]))
                prev_src = self._safe(self.pactl.default_source)
                prev_sink = self._safe(self.pactl.default_sink)
                st = VirtualMicState(
                    previous_default_source=prev_src, previous_default_sink=prev_sink, created_at=time.time()
                )
                ch_map = "mono" if self.channels == 1 else "front-left,front-right"
                try:
                    st.sink_module = self.pactl.load_module(
                        "module-null-sink",
                        f"sink_name={self.sink_name}",
                        f"rate={self.sample_rate}",
                        f"channels={self.channels}",
                        f"channel_map={ch_map}",
                        # Guillemets doubles autour de TOUTE la liste : sinon le serveur coupe la valeur au
                        # premier espace et les morceaux deviennent des arguments parasites (vérifié sur
                        # pipewire-pulse 1.0.5 : « pactl list » échoue alors en « Protocol error »).
                        "sink_properties=\"device.description='VoxShift-Interne (ne pas sélectionner)' "
                        'device.icon_name=audio-card node.virtual=true"',
                    )
                    self._save_state(st)
                    st.source_module = self.pactl.load_module(
                        "module-remap-source",
                        f"source_name={self.source_name}",
                        f"master={self.sink_name}.monitor",
                        f"channels={self.channels}",
                        f"channel_map={ch_map}",
                        f"source_properties=\"device.description='{_clean(self.description)}' "
                        'device.icon_name=audio-input-microphone device.form_factor=microphone"',
                    )
                    self._save_state(st)
                except AudioBackendError as exc:
                    self._unload(st)
                    raise VirtualMicrophoneError(
                        f"Création du micro virtuel impossible : {exc.message}",
                        hint="Consultez l'écran Diagnostic (état de PipeWire).",
                    ) from exc
                # WirePlumber peut basculer automatiquement le défaut sur le
                # nouveau périphérique : on rétablit celui de l'utilisateur.
                self._restore_defaults_if_hijacked(st)
                if not self._wait_exists(3.0):
                    raise VirtualMicrophoneError("Le micro virtuel n'est pas apparu dans le serveur audio.")
                log.info("Micro virtuel créé (modules %s/%s)", st.sink_module, st.source_module)
            if make_default and not st.made_default:
                if st.previous_default_source is None:
                    st.previous_default_source = self._safe(self.pactl.default_source)
                self.pactl.set_default_source(self.source_name)
                st.made_default = True
                self._save_state(st)
            return self.status()

    def _restore_defaults_if_hijacked(self, st: VirtualMicState) -> None:
        time.sleep(0.2)
        try:
            if st.previous_default_sink and self.pactl.default_sink() == self.sink_name:
                self.pactl.set_default_sink(st.previous_default_sink)
            if st.previous_default_source and self.pactl.default_source() in (
                self.source_name,
                f"{self.sink_name}.monitor",
            ):
                self.pactl.set_default_source(st.previous_default_source)
        except AudioBackendError:
            log.warning("Impossible de vérifier les périphériques par défaut")

    def _wait_exists(self, timeout: float) -> bool:
        end = time.monotonic() + timeout
        while time.monotonic() < end:
            if self.status().exists:
                return True
            time.sleep(0.1)
        return False

    # ----------------------------------------------------------- suppression
    def remove(self) -> None:
        """Supprime le micro virtuel et restaure la configuration audio précédente."""
        with self._lock:
            st = self._load_state()
            # 1) décharger par identifiants mémorisés (ne dépend d'aucun listing)
            self._unload(st)
            # 2) modules orphelins (plantage antérieur)
            try:
                for m in self._our_modules():
                    self.pactl.unload_module(int(m["index"]))
            except AudioBackendError as exc:
                log.warning("Recherche de modules orphelins impossible : %s", exc.message)
            # 3) périphériques par défaut d'origine
            try:
                self._restore_previous_defaults(st)
            except AudioBackendError as exc:
                log.warning("Restauration des périphériques par défaut impossible : %s", exc.message)
            with contextlib.suppress(FileNotFoundError):
                self.state_file.unlink()
            log.info("Micro virtuel supprimé, configuration audio restaurée")

    def _unload(self, st: VirtualMicState) -> None:
        for mid in (st.source_module, st.sink_module):
            if mid is not None:
                self.pactl.unload_module(int(mid))

    def _restore_previous_defaults(self, st: VirtualMicState) -> None:
        try:
            cur_src = self.pactl.default_source()
            cur_sink = self.pactl.default_sink()
        except AudioBackendError:
            return
        sources = {s["name"] for s in self.pactl.sources()}
        sinks = {s["name"] for s in self.pactl.sinks()}
        if cur_src in (self.source_name, f"{self.sink_name}.monitor") and st.previous_default_source in sources:
            self.pactl.set_default_source(st.previous_default_source)
        if cur_sink == self.sink_name and st.previous_default_sink in sinks:
            self.pactl.set_default_sink(st.previous_default_sink)

    def unset_default(self) -> None:
        with self._lock:
            st = self._load_state()
            self._restore_previous_defaults(st)
            st.made_default = False
            self._save_state(st)

    # ----------------------------------------------------------- vérification
    def verify_signal_path(self, duration_s: float = 0.6, freq: float = 440.0) -> tuple[bool, str]:
        """Envoie un signal test dans le sink et vérifie qu'il ressort du micro virtuel.

        Aucun son n'est joué sur les haut-parleurs et rien n'est enregistré sur disque.
        """
        from voxshift.audio.pulse_simple import PulseCapture, PulsePlayback

        sr = self.sample_rate
        if not self.status().exists:
            return False, "micro virtuel absent"
        t = np.arange(int(sr * duration_s)) / sr
        tone = (0.25 * np.sin(2 * np.pi * freq * t)).astype(np.float32)
        captured: list[np.ndarray] = []
        stop = threading.Event()
        errors: list[str] = []

        def rec():
            try:
                with PulseCapture(self.source_name, sr, 1, 480, stream_name="VoxShift — vérification") as cap:
                    while not stop.is_set():
                        captured.append(cap.read(480))
            except Exception as exc:  # pragma: no cover - dépend du serveur
                errors.append(str(exc))

        th = threading.Thread(target=rec, daemon=True)
        th.start()
        time.sleep(0.25)
        try:
            with PulsePlayback(self.sink_name, sr, 1, 40, stream_name="VoxShift — signal test") as pb:
                for i in range(0, len(tone), 480):
                    pb.write(tone[i : i + 480])
                pb.drain()
        except Exception as exc:
            stop.set()
            return False, f"écriture impossible : {exc}"
        time.sleep(0.3)
        stop.set()
        th.join(timeout=2)
        if errors:
            return False, f"lecture impossible : {errors[0]}"
        if not captured:
            return False, "aucun échantillon reçu"
        rec_sig = np.concatenate(captured)
        level = float(np.sqrt(np.mean(rec_sig**2))) if rec_sig.size else 0.0
        if level < 0.02:
            return False, f"signal non reçu (niveau {level:.4f})"
        spec = np.abs(np.fft.rfft(rec_sig * np.hanning(len(rec_sig))))
        peak_hz = np.argmax(spec) * sr / len(rec_sig)
        ok = abs(peak_hz - freq) < 15
        return ok, f"signal reçu, fréquence dominante {peak_hz:.0f} Hz, niveau {20 * np.log10(level):.1f} dBFS"

    @staticmethod
    def _safe(fn):
        try:
            return fn()
        except AudioBackendError:
            return None
