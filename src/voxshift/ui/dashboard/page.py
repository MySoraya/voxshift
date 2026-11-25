"""Tableau de bord : état général, moteur, micro, voix, micro virtuel, niveaux, latence, CPU/RAM."""

from __future__ import annotations

from PySide6.QtWidgets import QGridLayout, QHBoxLayout, QLabel, QPushButton, QVBoxLayout, QWidget

from voxshift.core.events import Event, EventType
from voxshift.ui.common import LevelMeter, StatCard, h1, muted


class DashboardPage(QWidget):
    def __init__(self, ctrl, theme: str):
        super().__init__()
        self.ctrl = ctrl
        self.app = ctrl.app
        self.setObjectName("page")
        root = QVBoxLayout(self)
        root.setContentsMargins(24, 20, 24, 20)
        root.setSpacing(14)
        top = QHBoxLayout()
        top.addWidget(h1("Tableau de bord"), 1)
        self.btn_call = QPushButton("📞  Mode appel")
        self.btn_call.setObjectName("primary")
        self.btn_call.setToolTip(
            "En un clic : micro virtuel créé ET choisi par défaut (Chrome/WhatsApp l'utilisent sans réglage).\n"
            "Votre micro habituel est rendu au système à l'arrêt."
        )
        self.btn_call.clicked.connect(lambda: ctrl.toggle_processing(call_mode=True))
        self.btn_start = QPushButton("▶  Activer la transformation")
        self.btn_start.clicked.connect(lambda: ctrl.toggle_processing())
        self.btn_bypass = QPushButton("Voix originale")
        self.btn_bypass.setCheckable(True)
        self.btn_bypass.setToolTip("Envoie temporairement votre vraie voix dans le micro virtuel (sans couper l'appel)")
        self.btn_bypass.toggled.connect(ctrl.set_bypass)
        top.addWidget(self.btn_bypass)
        top.addWidget(self.btn_start)
        top.addWidget(self.btn_call)
        root.addLayout(top)

        grid = QGridLayout()
        grid.setSpacing(12)
        self.c_state = StatCard("État général", theme)
        self.c_engine = StatCard("Moteur de conversion", theme)
        self.c_mic = StatCard("Microphone actif", theme)
        self.c_voice = StatCard("Voix sélectionnée", theme)
        self.c_vmic = StatCard("Micro virtuel (pour WhatsApp Web)", theme)
        self.c_latency = StatCard("Latence", theme)
        self.c_levels = StatCard("Niveau sonore", theme)
        self.c_perf = StatCard("Ressources (CPU / RAM)", theme)
        self.c_pitch = StatCard("Hauteur de voix (avant → après)", theme)
        cards = [
            self.c_state,
            self.c_engine,
            self.c_voice,
            self.c_vmic,
            self.c_mic,
            self.c_latency,
            self.c_levels,
            self.c_perf,
        ]
        for i, c in enumerate(cards):
            grid.addWidget(c, i // 4, i % 4)
        grid.addWidget(self.c_pitch, 2, 0, 1, 2)
        root.addLayout(grid)

        self.meter_in = LevelMeter(theme)
        self.meter_out = LevelMeter(theme)
        self.c_levels.extra.addWidget(QLabel("Entrée (votre micro)"))
        self.c_levels.extra.addWidget(self.meter_in)
        self.c_levels.extra.addWidget(QLabel("Sortie (micro virtuel)"))
        self.c_levels.extra.addWidget(self.meter_out)

        guide = muted(
            "<b>Utiliser avec WhatsApp Web</b> : 1) cliquez « Mode appel » ; 2) dans Chrome, ouvrez "
            "web.whatsapp.com : avec « Mode appel », rien à régler (rechargez la page) ; sinon choisissez « "
            f"{self.app.config.virtual_mic.description} » dans chrome://settings/content/microphone ; 3) lancez l'appel. Votre interlocuteur "
            "n'entend que la voix transformée. « Voix originale » rebascule instantanément sur votre vraie voix. "
            "VoxShift ne contrôle pas WhatsApp : il fournit seulement un microphone."
        )
        guide.setTextFormat(guide.textFormat())
        root.addWidget(guide)
        root.addStretch(1)
        self.refresh_static()

    # -------------------------------------------------------------- mises à jour
    def refresh_static(self) -> None:
        a = self.app
        try:
            mic = a.devices.current_input()
            self.c_mic.set(mic.description, mic.name, "ok")
        except Exception as exc:
            self.c_mic.set("Aucun micro", str(exc), "error")
        st = a.devices.vmic_status()
        if st is None:
            self.c_vmic.set("Serveur audio injoignable", "", "error")
        elif st.exists:
            self.c_vmic.set("Présent", f"« {a.config.virtual_mic.description} » — {st.source_state or 'prêt'}", "ok")
        else:
            self.c_vmic.set("Absent", "Créé automatiquement à l'activation", "idle")
        prof = a.current_profile
        if prof:
            self.c_voice.set(prof.name, f"{prof.category} — {prof.description[:90]}", "ok")
        else:
            self.c_voice.set("Aucune", "Choisissez une voix dans la Bibliothèque", "idle")
        self._engine_card()

    def _engine_card(self) -> None:
        conv = self.app.converter
        eng = conv.engine
        if conv.loading:
            self.c_engine.set("Chargement…", "Préparation du modèle", "info")
            return
        kind = "IA" if eng.is_ai else "non-IA"
        detail = f"{kind} · retard algorithmique {eng.algorithmic_latency_s * 1000:.0f} ms"
        if conv.fallback_reason:
            self.c_engine.set(eng.display_name, f"Repli : {conv.fallback_reason}", "warn")
        else:
            self.c_engine.set(eng.display_name, detail, "ok" if eng.is_ai else "info")

    def on_event(self, ev: Event) -> None:
        if ev.type == EventType.PIPELINE_STATS:
            s = ev.get("stats")
            self.meter_in.set_level(s.input_rms_db, s.input_peak_db)
            self.meter_out.set_level(s.output_rms_db, s.output_peak_db)
            self.c_levels.set(
                f"{s.input_rms_db:.0f} dBFS",
                "Saturation de l'entrée !" if s.clipping else "",
                "warn" if s.clipping else "ok",
            )
            ok = s.proc_p95_ms < s.block_ms
            self.c_latency.set(
                f"≈ {s.est_latency_ms:.0f} ms",
                f"calcul p50 {s.proc_p50_ms:.0f} ms / p95 {s.proc_p95_ms:.0f} ms pour des blocs de {s.block_ms:.0f} ms · "
                f"coupures {s.underruns}",
                "ok" if ok and s.underruns < 5 else "warn",
            )
            if s.input_f0_hz > 0:
                self.c_pitch.set(
                    f"{s.input_f0_hz:.0f} Hz → {s.output_f0_hz:.0f} Hz"
                    if s.output_f0_hz > 0
                    else f"{s.input_f0_hz:.0f} Hz → —",
                    "votre voix → voix envoyée (mesure YIN sur 0,4 s)"
                    + (" · réduction de bruit active" if s.denoise else ""),
                    "ok",
                )
            else:
                self.c_pitch.set(
                    "— (parlez)",
                    "mesurée pendant que vous parlez" + (" · réduction de bruit active" if s.denoise else ""),
                    "idle",
                )
            state = "Transformation ACTIVE" if not s.bypass else "Voix originale transmise"
            self.c_state.set(
                state, f"en marche depuis {s.uptime_s:.0f} s · {s.blocks} blocs", "warn" if not s.bypass else "info"
            )
        elif ev.type == EventType.PIPELINE_STOPPED:
            self.c_state.set("Arrêté", "Aucun son n'est capturé", "idle")
            self.c_latency.set("—", "")
            self.meter_in.set_level(-120, -120)
            self.meter_out.set_level(-120, -120)
            self.btn_start.setText("▶  Activer la transformation")
            self.btn_start.setObjectName("")
            self._repolish(self.btn_start)
            self.btn_call.setEnabled(True)
            self.c_pitch.set("—", "", "idle")
        elif ev.type == EventType.PIPELINE_STARTED:
            self.btn_start.setText("■  Arrêter")
            self.btn_start.setObjectName("danger")
            self._repolish(self.btn_start)
            self.btn_call.setEnabled(False)
        elif ev.type == EventType.PERFORMANCE:
            p = ev.get("sample")
            self.c_perf.set(
                f"{p.cpu_percent:.0f} % CPU · {p.rss_mb:.0f} Mo",
                f"système : {p.system_cpu_percent:.0f} % CPU, {p.system_ram_percent:.0f} % RAM"
                + (f" · GPU {p.gpu}" if p.gpu else ""),
                "ok" if p.system_cpu_percent < 85 else "warn",
            )
        elif ev.type in (
            EventType.ENGINE_READY,
            EventType.ENGINE_LOADING,
            EventType.ENGINE_FALLBACK,
            EventType.ENGINE_ERROR,
            EventType.VOICE_SELECTED,
            EventType.VMIC_CHANGED,
            EventType.DEVICES_CHANGED,
            EventType.CONFIG_CHANGED,
        ):
            self.refresh_static()
        elif ev.type == EventType.BYPASS_CHANGED:
            self.btn_bypass.blockSignals(True)
            self.btn_bypass.setChecked(bool(ev.get("bypass")))
            self.btn_bypass.blockSignals(False)

    @staticmethod
    def _repolish(w) -> None:
        w.style().unpolish(w)
        w.style().polish(w)
