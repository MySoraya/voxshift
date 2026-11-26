"""Paramètres : audio, micro virtuel, moteur IA, mode de traitement, latence, performance, confidentialité."""

from __future__ import annotations

from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDoubleSpinBox,
    QFormLayout,
    QGroupBox,
    QHBoxLayout,
    QLineEdit,
    QMessageBox,
    QPushButton,
    QScrollArea,
    QSpinBox,
    QVBoxLayout,
    QWidget,
)

from voxshift.core.events import Event, EventType
from voxshift.ui.common import error_text, h1, muted, run_async


def _spin(lo, hi, val, step=1, dec=None):
    if dec is None:
        s = QSpinBox()
    else:
        s = QDoubleSpinBox()
        s.setDecimals(dec)
        s.setSingleStep(step)
    s.setRange(lo, hi)
    s.setValue(val)
    return s


class SettingsPage(QWidget):
    def __init__(self, ctrl, theme: str):
        super().__init__()
        self.ctrl = ctrl
        self.app = ctrl.app
        self.setObjectName("page")
        outer = QVBoxLayout(self)
        outer.setContentsMargins(24, 20, 24, 20)
        top = QHBoxLayout()
        top.addWidget(h1("Paramètres"), 1)
        b_save = QPushButton("Enregistrer")
        b_save.setObjectName("primary")
        b_save.clicked.connect(self.save)
        top.addWidget(b_save)
        outer.addLayout(top)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        host = QWidget()
        root = QVBoxLayout(host)
        scroll.setWidget(host)
        outer.addWidget(scroll, 1)
        cfg = self.app.config

        # --- Audio
        g = QGroupBox("Audio")
        f = QFormLayout(g)
        self.in_dev = QComboBox()
        self.mon_dev = QComboBox()
        b_ref = QPushButton("Actualiser")
        b_ref.clicked.connect(self.fill_devices)
        row = QHBoxLayout()
        row.addWidget(self.in_dev, 1)
        row.addWidget(b_ref)
        f.addRow("Microphone physique", row)
        f.addRow("Sortie d'écoute (casque)", self.mon_dev)
        self.in_gain = _spin(-30, 30, cfg.audio.input_gain_db, 0.5, 1)
        self.out_gain = _spin(-30, 30, cfg.audio.output_gain_db, 0.5, 1)
        self.mon_gain = _spin(-60, 12, cfg.audio.monitor_gain_db, 0.5, 1)
        self.hpf = _spin(0, 400, cfg.audio.highpass_hz, 5, 0)
        self.gate = _spin(-100, -10, cfg.audio.noise_gate_db, 1, 0)
        self.denoise = _spin(0, 1, cfg.audio.denoise_strength, 0.1, 1)
        self.denoise.setToolTip(
            "0 = désactivée. Atténue le bruit de fond (~10 dB mesurés) avant la conversion ; +20 ms de latence."
        )
        self.safety = _spin(0, 1000, cfg.audio.safety_ms)
        self.reconnect = QCheckBox("Reconnexion automatique si un périphérique disparaît")
        self.reconnect.setChecked(cfg.audio.reconnect)
        f.addRow("Gain d'entrée (dB)", self.in_gain)
        f.addRow("Gain vers le micro virtuel (dB)", self.out_gain)
        f.addRow("Volume d'écoute (dB)", self.mon_gain)
        f.addRow("Filtre passe-haut (Hz)", self.hpf)
        f.addRow("Porte de bruit (dBFS)", self.gate)
        f.addRow("Réduction de bruit (0-1)", self.denoise)
        f.addRow("Marge anti-coupure (ms)", self.safety)
        f.addRow("", self.reconnect)
        root.addWidget(g)

        # --- Micro virtuel
        g = QGroupBox("Micro virtuel")
        f = QFormLayout(g)
        self.vm_desc = QLineEdit(cfg.virtual_mic.description)
        self.vm_create = QCheckBox("Créer le micro virtuel à l'activation")
        self.vm_create.setChecked(cfg.virtual_mic.create_on_start)
        self.vm_remove = QCheckBox("Le supprimer à la fermeture et restaurer la configuration audio")
        self.vm_remove.setChecked(cfg.virtual_mic.remove_on_exit)
        self.vm_default = QCheckBox("En faire le micro par défaut du système (restauré ensuite)")
        self.vm_default.setChecked(cfg.virtual_mic.set_as_default)
        f.addRow("Nom affiché dans Chrome", self.vm_desc)
        f.addRow("", self.vm_create)
        f.addRow("", self.vm_remove)
        f.addRow("", self.vm_default)
        row = QHBoxLayout()
        for label, fn in (
            ("Créer maintenant", self.vm_do_create),
            ("Vérifier la transmission", self.vm_do_verify),
            ("Supprimer et restaurer", self.vm_do_remove),
        ):
            b = QPushButton(label)
            b.clicked.connect(fn)
            row.addWidget(b)
        f.addRow(row)
        self.vm_status = muted("")
        f.addRow(self.vm_status)
        root.addWidget(g)

        # --- Moteur
        g = QGroupBox("Moteur de conversion")
        f = QFormLayout(g)
        self.mode = QComboBox()
        self.mode.addItem("Local (sur cet ordinateur)", "local")
        self.mode.addItem("Distant (serveur VoxShift que vous contrôlez)", "remote")
        self.mode.setCurrentIndex(max(0, self.mode.findData(cfg.engine.mode)))
        self.rvc_model = QComboBox()
        for mid, e in self.app.models.entries.items():
            if mid.startswith("rvc-base"):
                inst = "" if self.app.models.is_installed(mid) else " (non téléchargé)"
                self.rvc_model.addItem(e.title + inst, mid)
        self.rvc_model.setCurrentIndex(max(0, self.rvc_model.findData(cfg.engine.rvc_model)))
        self.f0 = QComboBox()
        self.f0.addItem("RMVPE — fidèle à l'intonation (recommandé)", "rmvpe")
        self.f0.addItem("YIN — sans modèle, plus léger", "yin")
        self.f0.setCurrentIndex(max(0, self.f0.findData(cfg.engine.f0_method)))
        self.block = _spin(0, 2000, cfg.engine.block_ms or 0, 10)
        self.block.setSpecialValueText("automatique")
        self.extra = _spin(0, 5000, cfg.engine.extra_context_ms, 100)
        self.xfade = _spin(10, 200, cfg.engine.crossfade_ms, 10)
        self.threads = _spin(0, 64, cfg.engine.torch_threads)
        self.threads.setSpecialValueText("automatique")
        self.rms = _spin(0, 1, cfg.engine.rms_mix_rate, 0.05, 2)
        self.silence = _spin(-100, 0, cfg.engine.silence_threshold_db, 1, 0)
        self.fallback = QCheckBox("Basculer sur le moteur DSP si l'IA ne tient pas le temps réel")
        self.fallback.setChecked(cfg.engine.auto_fallback)
        f.addRow("Mode de traitement", self.mode)
        f.addRow("Générateur RVC des voix intégrées", self.rvc_model)
        f.addRow("Estimation de hauteur", self.f0)
        f.addRow("Taille de bloc (ms)", self.block)
        f.addRow("Contexte donné à l'IA (ms)", self.extra)
        f.addRow("Fondu entre blocs (ms)", self.xfade)
        f.addRow("Threads de calcul", self.threads)
        f.addRow("Suivi d'intensité par défaut", self.rms)
        f.addRow("Seuil de silence IA (dBFS)", self.silence)
        f.addRow("", self.fallback)
        f.addRow(
            muted(
                "Latence ≈ bloc + fondu + temps de calcul + tampons. Un bloc plus petit réduit la latence mais "
                "exige un processeur plus rapide ; plus de contexte rend la voix plus naturelle mais coûte du calcul. "
                "Les changements de moteur s'appliquent à la prochaine sélection de voix."
            )
        )
        root.addWidget(g)

        # --- Distant
        g = QGroupBox("Serveur distant (optionnel)")
        f = QFormLayout(g)
        self.r_host = QLineEdit(cfg.remote.host)
        self.r_port = _spin(1, 65535, cfg.remote.port)
        self.r_token = QLineEdit(cfg.remote.token)
        self.r_token.setEchoMode(QLineEdit.Password)
        self.r_tls = QCheckBox("Chiffrement TLS")
        self.r_tls.setChecked(cfg.remote.use_tls)
        self.r_ca = QLineEdit(cfg.remote.ca_file)
        self.r_timeout = _spin(100, 30000, cfg.remote.timeout_ms, 100)
        f.addRow("Hôte", self.r_host)
        f.addRow("Port", self.r_port)
        f.addRow("Jeton", self.r_token)
        f.addRow("", self.r_tls)
        f.addRow("Certificat CA (PEM)", self.r_ca)
        f.addRow("Délai maximal (ms)", self.r_timeout)
        f.addRow(
            muted(
                "Lancez sur la machine GPU : voxshift-server --host 0.0.0.0 --token <secret> [--cert --key]. "
                "Aucun serveur payant n'est requis ; VoxShift reste entièrement fonctionnel en local."
            )
        )
        root.addWidget(g)

        # --- Confidentialité
        g = QGroupBox("Confidentialité")
        f = QFormLayout(g)
        self.allow_remote = QCheckBox("J'autorise l'envoi de ma voix vers le serveur distant configuré ci-dessus")
        self.allow_remote.setChecked(cfg.privacy.allow_remote_audio)
        self.allow_remote.toggled.connect(self._confirm_remote)
        self.warn_active = QCheckBox("Afficher un avertissement lorsque la transformation est active")
        self.warn_active.setChecked(cfg.privacy.show_activation_warning)
        self.watermark = QCheckBox("Tatouer les fichiers produits (AudioSeal) : preuve qu'un audio a été transformé")
        self.watermark.setChecked(cfg.privacy.watermark_exports)
        self.audit_on = QCheckBox("Tenir le registre d'audit (dates, voix, consentements ; aucune donnée audio)")
        self.audit_on.setChecked(cfg.privacy.audit_log)
        f.addRow("", self.allow_remote)
        f.addRow("", self.warn_active)
        f.addRow("", self.watermark)
        f.addRow("", self.audit_on)
        f.addRow(
            muted(
                "VoxShift n'enregistre jamais vos conversations, n'envoie aucune télémétrie et ne journalise "
                "aucune donnée audio."
            )
        )
        root.addWidget(g)

        # --- Interface
        g = QGroupBox("Interface")
        f = QFormLayout(g)
        self.theme = QComboBox()
        self.theme.addItem("Sombre", "dark")
        self.theme.addItem("Clair", "light")
        self.theme.setCurrentIndex(max(0, self.theme.findData(cfg.ui.theme)))
        f.addRow("Thème (au prochain démarrage)", self.theme)
        root.addWidget(g)
        root.addStretch(1)
        self.fill_devices()
        self._vm_refresh()

    # ------------------------------------------------------------------ périph.
    def fill_devices(self) -> None:
        cfg = self.app.config
        for combo, items, cur in (
            (self.in_dev, self._safe(self.app.devices.inputs), cfg.audio.input_device),
            (self.mon_dev, self._safe(self.app.devices.outputs), cfg.audio.monitor_device),
        ):
            combo.clear()
            combo.addItem("Par défaut du système", None)
            for d in items:
                combo.addItem(d.label, d.name)
            combo.setCurrentIndex(max(0, combo.findData(cur)))

    @staticmethod
    def _safe(fn):
        try:
            return fn()
        except Exception:
            return []

    def _confirm_remote(self, checked: bool) -> None:
        if checked:
            r = QMessageBox.question(
                self,
                "Mode distant",
                "Votre voix sera envoyée en continu au serveur configuré pendant le traitement. "
                "N'activez ceci que pour un serveur que vous contrôlez. Confirmer ?",
            )
            if r != QMessageBox.Yes:
                self.allow_remote.blockSignals(True)
                self.allow_remote.setChecked(False)
                self.allow_remote.blockSignals(False)

    # ------------------------------------------------------------------ actions
    def save(self) -> None:
        a = self.app
        try:
            a.update_config(
                "audio",
                input_device=self.in_dev.currentData(),
                monitor_device=self.mon_dev.currentData(),
                input_gain_db=self.in_gain.value(),
                output_gain_db=self.out_gain.value(),
                monitor_gain_db=self.mon_gain.value(),
                highpass_hz=self.hpf.value(),
                noise_gate_db=self.gate.value(),
                denoise_strength=self.denoise.value(),
                safety_ms=self.safety.value(),
                reconnect=self.reconnect.isChecked(),
            )
            a.update_config(
                "virtual_mic",
                description=self.vm_desc.text().strip() or "VoxShift Microphone",
                create_on_start=self.vm_create.isChecked(),
                remove_on_exit=self.vm_remove.isChecked(),
                set_as_default=self.vm_default.isChecked(),
            )
            a.update_config(
                "engine",
                mode=self.mode.currentData(),
                rvc_model=self.rvc_model.currentData(),
                f0_method=self.f0.currentData(),
                block_ms=self.block.value() or None,
                extra_context_ms=self.extra.value(),
                crossfade_ms=self.xfade.value(),
                torch_threads=self.threads.value(),
                rms_mix_rate=self.rms.value(),
                silence_threshold_db=self.silence.value(),
                auto_fallback=self.fallback.isChecked(),
            )
            a.update_config(
                "remote",
                host=self.r_host.text().strip(),
                port=self.r_port.value(),
                token=self.r_token.text(),
                use_tls=self.r_tls.isChecked(),
                ca_file=self.r_ca.text().strip(),
                timeout_ms=self.r_timeout.value(),
            )
            a.update_config(
                "privacy",
                allow_remote_audio=self.allow_remote.isChecked(),
                show_activation_warning=self.warn_active.isChecked(),
                watermark_exports=self.watermark.isChecked(),
                audit_log=self.audit_on.isChecked(),
            )
            a.update_config("ui", theme=self.theme.currentData())
            a.converter.crossfade_ms = a.config.engine.crossfade_ms
            a.converter.extra_context_ms = a.config.engine.extra_context_ms
            a.devices.vmic.description = a.config.virtual_mic.description
            self.ctrl.status("Paramètres enregistrés dans config/user.yaml")
            if a.current_profile and not a.pipeline.running:
                self.ctrl.select_voice(a.current_profile.id, quiet=True)
        except Exception as exc:
            QMessageBox.warning(self, "Paramètres", error_text(exc))

    def vm_do_create(self) -> None:
        run_async(
            self.app.devices.create_vmic,
            lambda _: self._vm_refresh(),
            lambda e: QMessageBox.warning(self, "Micro virtuel", error_text(e)),
        )

    def vm_do_remove(self) -> None:
        if self.app.pipeline.running:
            QMessageBox.information(self, "Micro virtuel", "Arrêtez d'abord la transformation.")
            return
        run_async(
            self.app.devices.remove_vmic,
            lambda _: self._vm_refresh(),
            lambda e: QMessageBox.warning(self, "Micro virtuel", error_text(e)),
        )

    def vm_do_verify(self) -> None:
        if self.app.pipeline.running:
            QMessageBox.information(
                self, "Micro virtuel", "La vérification envoie un signal test : arrêtez d'abord la transformation."
            )
            return
        self.vm_status.setText("Vérification en cours (signal test inaudible sur vos haut-parleurs)…")
        run_async(
            self.app.devices.verify_vmic,
            lambda r: self.vm_status.setText(("✔ " if r[0] else "✖ ") + r[1]),
            lambda e: self.vm_status.setText("✖ " + error_text(e)),
        )

    def _vm_refresh(self) -> None:
        st = self.app.devices.vmic_status()
        if st is None:
            self.vm_status.setText("Serveur audio injoignable")
        elif st.exists:
            self.vm_status.setText(
                f"✔ « {self.app.config.virtual_mic.description} » présent ({st.source_state})"
                + (" — micro par défaut" if st.is_default else "")
            )
        else:
            self.vm_status.setText("Micro virtuel absent")

    def on_event(self, ev: Event) -> None:
        if ev.type == EventType.DEVICES_CHANGED:
            self.fill_devices()
        if ev.type in (EventType.VMIC_CHANGED, EventType.DEVICES_CHANGED):
            self._vm_refresh()
