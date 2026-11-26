"""Interface en ligne de commande : ``voxshift-cli <commande>``.

Toutes les fonctions sont aussi accessibles sans interface graphique, ce qui
permet de tester VoxShift indépendamment de WhatsApp Web.
"""

from __future__ import annotations

import argparse
import json
import logging
import os
import signal
import sys
import threading
import time
from pathlib import Path

import numpy as np

from voxshift import __version__
from voxshift.core.exceptions import VoxShiftError
from voxshift.core.logging import setup_logging
from voxshift.core.paths import get_paths

log = logging.getLogger("voxshift.cli")


def _app():
    from voxshift.app.application import VoxShiftApplication

    return VoxShiftApplication()


def _demo_audio(paths) -> tuple[np.ndarray, str]:
    from voxshift.audio.audio_io import read_wav

    for p in sorted(paths.samples_dir.glob("*.wav")):
        x, _ = read_wav(p, 48000)
        return x, p.name
    raise VoxShiftError(
        "Aucun extrait de démonstration dans assets/samples/",
        hint="Lancez ./scripts/install.sh (télécharge un extrait LibriSpeech CC BY 4.0) ou fournissez --input fichier.wav",
    )


def _load_input(args, paths) -> tuple[np.ndarray, str]:
    from voxshift.audio.audio_io import read_wav

    if getattr(args, "input", None):
        x, _ = read_wav(Path(args.input), 48000)
        return x, Path(args.input).name
    return _demo_audio(paths)


# ------------------------------------------------------------------ commandes
def cmd_devices(args) -> int:
    from voxshift.audio.devices import DeviceManager

    dm = DeviceManager()
    srv = dm.server_info()
    print(f"Serveur audio : {srv.name} {srv.version}")
    print("\nMicrophones :")
    for d in dm.inputs(include_voxshift=True):
        mark = "*" if d.is_default else " "
        tag = " [VoxShift]" if d.is_voxshift else ""
        print(f" {mark} {d.description}{tag}\n     {d.name}  ({d.sample_spec}, {d.state})")
    print("\nSorties :")
    for d in dm.outputs(include_voxshift=True):
        mark = "*" if d.is_default else " "
        tag = " [VoxShift]" if d.is_voxshift else ""
        print(f" {mark} {d.description}{tag}\n     {d.name}  ({d.sample_spec}, {d.state})")
    return 0


def cmd_vmic(args) -> int:
    app = _app()
    ds = app.devices
    if args.action == "create":
        st = ds.create_vmic()
        print(f"Micro virtuel prêt : « {app.config.virtual_mic.description} » ({app.config.virtual_mic.source_name})")
        print("Sélectionnez-le dans Chrome / WhatsApp Web comme microphone.")
        return 0 if st.exists else 1
    if args.action == "remove":
        ds.remove_vmic()
        print("Micro virtuel supprimé, configuration audio restaurée.")
        return 0
    if args.action == "verify":
        ok, msg = ds.verify_vmic()
        print(("OK : " if ok else "ÉCHEC : ") + msg)
        return 0 if ok else 1
    st = ds.vmic_status()
    print(json.dumps(st.__dict__ if st else {"error": "serveur audio injoignable"}, ensure_ascii=False, indent=2))
    return 0


def cmd_voices(args) -> int:
    app = _app()
    for p in app.voices.list():
        ok, why = app.voices.model_available(p)
        info = app.registry.get(p.engine)
        kind = "IA" if (info and info.is_ai) else "DSP"
        status = "prête" if ok else f"indisponible ({why})"
        print(f"{p.id:24s} {p.category:20s} {kind:3s}  {p.name} — {status}")
    for e in app.voices.errors:
        print("! " + e)
    return 0


def cmd_models(args) -> int:
    app = _app()
    mm = app.models
    if args.action == "list" or args.action == "verify":
        for s in mm.all_status(verify=args.action == "verify"):
            e = s.entry
            state = "installé" if s.installed else "absent"
            if s.verified is True:
                state += ", SHA-256 OK"
            elif s.verified is False:
                state += f", ERREUR : {s.problem}"
            print(
                f"{e.id:16s} {e.total_size / 1e6:7.1f} Mo  {'requis' if e.required else 'option'}  {state}  — {e.license}"
            )
        return 0
    ids = args.ids or [m for m, e in mm.entries.items() if e.required]

    def progress(mid, done, total):
        pct = 100 * done / total if total else 100
        sys.stdout.write(f"\r{mid}: {pct:5.1f} % ({done / 1e6:.1f}/{total / 1e6:.1f} Mo)")
        sys.stdout.flush()

    for mid in ids:
        mm.download(mid, progress)
        print(f"\r{mid}: installé et vérifié" + " " * 30)
    return 0


def cmd_convert(args) -> int:
    from voxshift.audio.audio_io import write_wav

    app = _app()
    x, name = _load_input(args, app.paths)
    t0 = time.perf_counter()
    y = app.preview(args.voice, x)
    y = app.finalize_export(y, "conversion de fichier")
    dt = time.perf_counter() - t0
    write_wav(Path(args.output), y, 48000)
    print(f"{name} → {args.output} ({len(x) / 48000:.1f} s audio traités en {dt:.1f} s, voix {args.voice})")
    return 0


def cmd_bench(args) -> int:
    """Mesure réelle du moteur : temps de calcul par bloc (p50/p95), facteur temps réel, CPU, RAM."""
    import psutil

    app = _app()
    x, name = _load_input(args, app.paths)
    prof = app.voices.get(args.voice)
    spec = app.voices.engine_spec(prof)
    if args.block_ms:
        spec.block_ms = args.block_ms
    if args.extra_ms is not None:
        app.converter.extra_context_ms = args.extra_ms
    if args.f0:
        spec.params["f0_method"] = args.f0
    if args.model:
        app.store.config.engine.rvc_model = args.model  # en mémoire seulement (pas d'écriture de config)
        spec = app.voices.engine_spec(prof)
        if args.block_ms:
            spec.block_ms = args.block_ms
    proc = psutil.Process(os.getpid())
    t_load = time.perf_counter()
    eng = app.build_engine(spec)
    load_s = time.perf_counter() - t_load
    n = eng.block_frames
    seconds = args.seconds
    reps = int(np.ceil(seconds * 48000 / len(x)))
    sig = np.tile(x, reps)[: int(seconds * 48000)]
    times = []
    stage = []
    proc.cpu_percent(None)
    t_all = time.perf_counter()
    for i in range(0, len(sig) - n + 1, n):
        t0 = time.perf_counter()
        eng.process(sig[i : i + n])
        times.append(time.perf_counter() - t0)
        if hasattr(eng, "times"):
            stage.append((eng.times.hubert, eng.times.f0, eng.times.synth))
    wall = time.perf_counter() - t_all
    cpu = proc.cpu_percent(None) / (psutil.cpu_count() or 1)
    arr = np.array(times) * 1000
    budget = 1000 * n / 48000
    res = {
        "voice": args.voice,
        "engine": eng.display_name,
        "is_ai": eng.is_ai,
        "input": name,
        "audio_seconds": round(len(sig) / 48000, 1),
        "block_ms": round(budget, 1),
        "algorithmic_latency_ms": round(1000 * eng.algorithmic_latency_s, 1),
        "load_s": round(load_s, 2),
        "blocks": len(times),
        "proc_p50_ms": round(float(np.percentile(arr, 50)), 1),
        "proc_p95_ms": round(float(np.percentile(arr, 95)), 1),
        "proc_max_ms": round(float(arr.max()), 1),
        "rtf_p50": round(float(np.percentile(arr, 50)) / budget, 3),
        "rtf_p95": round(float(np.percentile(arr, 95)) / budget, 3),
        "realtime_ok": bool(np.percentile(arr, 95) < budget),
        "est_latency_ms": round(
            1000 * eng.algorithmic_latency_s + float(np.percentile(arr, 50)) + app.config.audio.safety_ms + 30, 1
        ),
        "cpu_percent_machine": round(cpu, 1),
        "rss_mb": round(proc.memory_info().rss / 1e6, 0),
        "wall_s": round(wall, 1),
    }
    if stage and any(s[0] for s in stage):
        st = np.array([s for s in stage if s[0] > 0]) * 1000
        res["stage_p50_ms"] = {
            "hubert": round(float(np.median(st[:, 0])), 1),
            "f0": round(float(np.median(st[:, 1])), 1),
            "synth": round(float(np.median(st[:, 2])), 1),
        }
    if hasattr(eng, "describe"):
        res["engine_detail"] = eng.describe()
    eng.close()
    print(json.dumps(res, ensure_ascii=False, indent=2))
    if args.json_out:
        Path(args.json_out).write_text(json.dumps(res, ensure_ascii=False, indent=2), encoding="utf-8")
    return 0


def cmd_test_route(args) -> int:
    """Test complet : extrait → pipeline → micro virtuel → relecture du micro virtuel."""
    from voxshift.audio.capture import ArraySource
    from voxshift.audio.pulse_simple import PulseCapture
    from voxshift.voice_engine.dsp_utils import frame_rms

    app = _app()
    x, name = _load_input(args, app.paths)
    x = x[: int(args.seconds * 48000)]
    print(f"Création du micro virtuel… (voix {args.voice}, extrait {name})")
    app.devices.create_vmic()
    app.select_voice(args.voice, blocking=True)
    ref = app.preview(args.voice, x)  # sortie attendue (même moteur, hors-ligne)
    vm = app.config.virtual_mic
    captured: list[np.ndarray] = []
    stop = threading.Event()

    def rec():
        with PulseCapture(vm.source_name, 48000, 1, 480, stream_name="VoxShift — test de routage") as cap:
            while not stop.is_set():
                captured.append(cap.read(480))

    th = threading.Thread(target=rec, daemon=True)
    th.start()
    time.sleep(0.3)
    src = ArraySource(np.concatenate([x, np.zeros(48000 * 2, dtype=np.float32)]), 48000, realtime=True)
    app.pipeline.opt = app.pipeline_options()
    app.pipeline.start(lambda: src, app.devices.vmic_sink_factory(), None)
    src.exhausted.wait(timeout=len(x) / 48000 + 30)
    time.sleep(1.0)
    stats = app.pipeline.stats()
    app.pipeline.stop()
    stop.set()
    th.join(timeout=2)
    got = np.concatenate(captured) if captured else np.zeros(0, dtype=np.float32)
    # Alignement par enveloppe (robuste à la transformation de timbre)
    e_ref = frame_rms(ref, 960, 480)
    e_got = frame_rms(got, 960, 480)
    level_db = 20 * np.log10(max(float(np.sqrt(np.mean(got**2))) if got.size else 0.0, 1e-9))
    corr, lag = 0.0, 0
    if len(e_got) > len(e_ref) and e_ref.std() > 0:
        a = (e_ref - e_ref.mean()) / e_ref.std()
        best = -1.0
        for k in range(0, len(e_got) - len(e_ref)):
            b = e_got[k : k + len(e_ref)]
            if b.std() == 0:
                continue
            c = float(np.mean(a * (b - b.mean()) / b.std()))
            if c > best:
                best, lag = c, k
        corr = best
    ok = level_db > -45 and corr > 0.6
    res = {
        "voice": args.voice,
        "engine": stats.engine_display,
        "is_ai": stats.is_ai,
        "captured_s": round(len(got) / 48000, 2),
        "captured_level_dbfs": round(level_db, 1),
        "envelope_correlation_with_expected": round(corr, 3),
        "measured_offset_ms": lag * 10,
        "proc_p50_ms": round(stats.proc_p50_ms, 1),
        "proc_p95_ms": round(stats.proc_p95_ms, 1),
        "underruns": stats.underruns,
        "result": "OK" if ok else "ÉCHEC",
    }
    print(json.dumps(res, ensure_ascii=False, indent=2))
    if not args.keep_vmic and app.config.virtual_mic.remove_on_exit:
        app.devices.remove_vmic()
    return 0 if ok else 1


def cmd_run(args) -> int:
    """Traitement sans interface : micro → voix → micro virtuel, jusqu'à Ctrl+C ou `stop`."""
    app = _app()
    app.devices.start_watching()
    stop = threading.Event()
    signal.signal(signal.SIGINT, lambda *a: stop.set())
    signal.signal(signal.SIGTERM, lambda *a: stop.set())
    try:
        app.select_voice(args.voice or app.config.engine.default_profile, blocking=True)
        app.start_processing(monitor=args.monitor)
        print("⚠ Transformation vocale ACTIVE — votre interlocuteur entendra la voix transformée.")
        print(f"Sélectionnez « {app.config.virtual_mic.description} » comme micro dans Chrome. Ctrl+C pour arrêter.")
        t_end = time.monotonic() + args.duration if args.duration else None
        while not stop.wait(2.0):
            s = app.pipeline.stats()
            print(
                f"\r{s.engine_display:18s} entrée {s.input_rms_db:6.1f} dB · calcul p50 {s.proc_p50_ms:5.0f} ms"
                f" p95 {s.proc_p95_ms:5.0f} ms · latence ≈ {s.est_latency_ms:5.0f} ms · coupures {s.underruns}",
                end="",
            )
            if t_end and time.monotonic() > t_end:
                break
        print()
    finally:
        app.shutdown()
    return 0


def cmd_calibrate(args) -> int:
    """Mesure la hauteur moyenne de votre voix (rien n'est enregistré sur disque)."""
    from voxshift.audio.pulse_simple import PulseCapture
    from voxshift.voice_engine.dsp_utils import median_f0, resample, yin_f0

    app = _app()
    dev = app.devices.current_input()
    print(f"Parlez normalement pendant {args.seconds} s dans « {dev.description} »…")
    chunks = []
    with PulseCapture(dev.name, 48000, 1, 480, stream_name="VoxShift — calibration") as cap:
        for _ in range(int(args.seconds * 100)):
            chunks.append(cap.read(480))
    x16 = resample(np.concatenate(chunks), 48000, 16000)
    f0 = median_f0(yin_f0(x16, 16000, 160))
    del chunks, x16
    if f0 is None:
        print("Pas assez de voix détectée. Recommencez plus près du micro.")
        return 1
    app.update_config("calibration", user_f0_hz=round(f0, 1))
    print(f"Hauteur moyenne mesurée : {f0:.0f} Hz (enregistrée dans la configuration)")
    return 0


def cmd_diagnostics(args) -> int:
    from voxshift.services.diagnostic_service import DiagnosticService

    app = _app()
    rep = DiagnosticService(app).run(verify_models=args.verify_models, test_vmic_signal=args.test_vmic)
    print(rep.to_json() if args.json else rep.to_text())
    if args.output:
        Path(args.output).write_text(rep.to_text(), encoding="utf-8")
    return 0 if rep.worst != "error" else 2


def cmd_import_voice(args) -> int:
    from voxshift.services.voice_service import Consent

    app = _app()
    consent = None
    if args.identity == "real-person":
        consent = Consent(
            subject_name=args.subject or "",
            granted_on=args.consent_date or "",
            scope=args.scope or "",
            declared_by=args.declared_by or "",
            evidence_file=args.evidence,
        )
    prof = app.voices.import_rvc_model(
        args.name,
        args.category,
        args.description or "",
        Path(args.pth),
        consent,
        args.identity,
        Path(args.index) if args.index else None,
    )
    print(f"Voix importée : {prof.id}")
    return 0


def _record(app, seconds: float) -> np.ndarray:
    from voxshift.audio.pulse_simple import PulseCapture

    dev = app.devices.current_input()
    print(f"Enregistrement de {seconds:.0f} s sur « {dev.description} »… parlez maintenant.")
    chunks = []
    with PulseCapture(dev.name, 48000, 1, 480, stream_name="VoxShift — enregistrement") as cap:
        for _ in range(int(seconds * 100)):
            chunks.append(cap.read(480))
    print("Enregistrement terminé (gardé en mémoire uniquement).")
    return np.concatenate(chunks)


def cmd_clone(args) -> int:
    """Voix clonée sans entraînement (OpenVoice V2) : création puis conversion d'enregistrements."""
    from voxshift.audio.audio_io import export_audio, read_wav
    from voxshift.services.voice_service import Consent

    app = _app()
    app.ensure_torch()
    if args.action == "create":
        if args.reference:
            ref, _ = read_wav(Path(args.reference), 48000)
        else:
            ref = _record(app, args.record)
        consent = None
        if args.identity == "real-person":
            consent = Consent(
                subject_name=args.subject or "",
                granted_on=args.consent_date or "",
                scope=args.scope or "",
                declared_by=args.declared_by or "",
                evidence_file=args.evidence,
            )
        prof = app.voices.create_cloned_voice(args.name, ref, 48000, consent, args.identity)
        del ref
        print(f"Voix clonée créée : {prof.id} (seule l'empreinte vocale est enregistrée)")
        return 0
    prof = app.voices.get(args.voice)
    if args.input:
        x, _ = read_wav(Path(args.input), 48000)
    else:
        x = _record(app, args.record)
    t0 = time.perf_counter()
    y = app.voices.clone_convert(prof, x, 48000, progress=lambda f: print(f"\r  conversion {f * 100:5.1f} %", end=""))
    print()
    y = app.finalize_export(y, "voix clonée")
    out = export_audio(Path(args.output), y, 48000)
    print(f"{len(x) / 48000:.1f} s converties en {time.perf_counter() - t0:.1f} s → {out}")
    return 0


def cmd_control(args) -> int:
    """Pilote l'interface en cours (pour un raccourci clavier GNOME)."""
    if not hasattr(signal, "SIGUSR1"):
        print("Commande indisponible sous Windows : utilisez l'icône VoxShift de la barre des tâches.")
        return 1
    pid_file = get_paths().run_dir / "voxshift.pid"
    try:
        pid = int(pid_file.read_text().strip())
        os.kill(pid, signal.SIGUSR1 if args.action == "bypass" else signal.SIGUSR2)
    except (OSError, ValueError):
        print("VoxShift n'est pas lancé (./scripts/start.sh).")
        return 1
    print(
        {"bypass": "Bascule voix originale / transformée envoyée.", "call": "Bascule Mode appel envoyée."}[args.action]
    )
    return 0


def cmd_watermark(args) -> int:
    """Tatouage AudioSeal : vérifier si un fichier a été produit par VoxShift, ou tatouer un fichier."""
    from voxshift.audio.audio_io import read_wav, write_wav

    app = _app()
    wm = app.watermarker()
    x, sr = read_wav(Path(args.input), 48000)
    if args.action == "detect":
        d = wm.detect(x, sr)
        verdict = "TATOUÉ (transformé par VoxShift)" if d.watermarked else "aucune marque VoxShift détectée"
        print(f"{Path(args.input).name} : {verdict} — probabilité {d.probability:.3f}")
        return 0
    if not args.output:
        print("Indiquez le fichier de sortie.")
        return 1
    write_wav(Path(args.output), wm.embed(x, sr), sr)
    print(f"Fichier tatoué : {args.output}")
    return 0


def cmd_audit(args) -> int:
    """Registre d'audit : afficher, vérifier l'intégrité, exporter en CSV."""
    app = _app()
    if args.action == "verify":
        r = app.audit.verify()
        print(
            f"{'✔ intègre' if r.ok else '✖ ALTÉRÉ'} — {r.entries} entrée(s)"
            + (f", problème à l'entrée {r.first_invalid} : {r.reason}" if not r.ok else "")
        )
        return 0 if r.ok else 2
    if args.action == "export":
        print(f"Exporté : {app.audit.export_csv(Path(args.output or 'audit_voxshift.csv'))}")
        return 0
    for e in app.audit.entries()[-args.last :]:
        print(f"{e['seq']:5d} {e['time']} {e['event']:24s} {json.dumps(e['details'], ensure_ascii=False)}")
    return 0


def cmd_stop(args) -> int:
    pid_file = get_paths().run_dir / "voxshift.pid"
    try:
        pid = int(pid_file.read_text().strip())
    except (OSError, ValueError):
        print("Aucune instance VoxShift en cours.")
        return 0
    try:
        os.kill(pid, signal.SIGTERM)
        print(f"Arrêt demandé à VoxShift (pid {pid}).")
    except ProcessLookupError:
        pid_file.unlink(missing_ok=True)
        print("Instance déjà arrêtée (fichier pid nettoyé).")
    return 0


# ----------------------------------------------------------------- analyseur
def build_parser() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(prog="voxshift-cli", description=f"VoxShift {__version__} — ligne de commande")
    ap.add_argument("-v", "--verbose", action="store_true")
    sub = ap.add_subparsers(dest="cmd", required=True)

    sub.add_parser("devices", help="lister micros et sorties").set_defaults(fn=cmd_devices)

    p = sub.add_parser("vmic", help="gérer le micro virtuel")
    p.add_argument("action", choices=["create", "remove", "status", "verify"])
    p.set_defaults(fn=cmd_vmic)

    sub.add_parser("voices", help="lister la bibliothèque vocale").set_defaults(fn=cmd_voices)

    p = sub.add_parser("models", help="modèles IA")
    p.add_argument("action", choices=["list", "download", "verify"])
    p.add_argument("ids", nargs="*")
    p.set_defaults(fn=cmd_models)

    p = sub.add_parser("convert", help="convertir un fichier WAV (test hors ligne)")
    p.add_argument("--voice", required=True)
    p.add_argument("--input", help="WAV d'entrée (défaut : extrait de démonstration)")
    p.add_argument("output")
    p.set_defaults(fn=cmd_convert)

    p = sub.add_parser("bench", help="mesurer les performances réelles d'une voix")
    p.add_argument("--voice", required=True)
    p.add_argument("--input")
    p.add_argument("--seconds", type=float, default=20.0)
    p.add_argument("--block-ms", type=int)
    p.add_argument("--extra-ms", type=int)
    p.add_argument("--f0", choices=["rmvpe", "yin"])
    p.add_argument("--model", help="générateur RVC (rvc-base-32k|40k|48k)")
    p.add_argument("--json-out")
    p.set_defaults(fn=cmd_bench)

    p = sub.add_parser("test-route", help="test complet du micro virtuel (indépendant de WhatsApp)")
    p.add_argument("--voice", default="dsp-feminin")
    p.add_argument("--input")
    p.add_argument("--seconds", type=float, default=6.0)
    p.add_argument("--keep-vmic", action="store_true")
    p.set_defaults(fn=cmd_test_route)

    p = sub.add_parser("run", help="traitement en continu sans interface")
    p.add_argument("--voice")
    p.add_argument("--monitor", action="store_true", help="s'écouter dans le casque")
    p.add_argument("--duration", type=float, help="arrêt automatique après N secondes")
    p.set_defaults(fn=cmd_run)

    p = sub.add_parser("calibrate", help="mesurer la hauteur de votre voix")
    p.add_argument("--seconds", type=float, default=6.0)
    p.set_defaults(fn=cmd_calibrate)

    p = sub.add_parser("diagnostics", help="rapport de diagnostic")
    p.add_argument("--json", action="store_true")
    p.add_argument("--verify-models", action="store_true")
    p.add_argument("--test-vmic", action="store_true", help="envoie un signal test dans le micro virtuel")
    p.add_argument("--output")
    p.set_defaults(fn=cmd_diagnostics)

    p = sub.add_parser("import-voice", help="importer un modèle RVC (.pth)")
    p.add_argument("--name", required=True)
    p.add_argument("--pth", required=True)
    p.add_argument("--index")
    p.add_argument("--category", default="Naturel personnalisé")
    p.add_argument("--description")
    p.add_argument("--identity", choices=["self", "real-person", "synthetic", "anonymous-corpus"], required=True)
    p.add_argument("--subject", help="nom de la personne (si real-person)")
    p.add_argument("--consent-date", help="AAAA-MM-JJ")
    p.add_argument("--scope", help="usage autorisé")
    p.add_argument("--declared-by")
    p.add_argument("--evidence", help="justificatif de consentement (PDF, image…)")
    p.set_defaults(fn=cmd_import_voice)

    p = sub.add_parser("clone", help="voix clonée (sans entraînement) : create | convert")
    csub = p.add_subparsers(dest="action", required=True)
    c = csub.add_parser("create", help="créer une voix clonée à partir d'un extrait (≥ 5 s, idéalement 30 s)")
    c.add_argument("--name", required=True)
    g = c.add_mutually_exclusive_group(required=True)
    g.add_argument("--reference", help="fichier WAV de la personne")
    g.add_argument("--record", type=float, help="enregistrer N secondes au micro")
    c.add_argument("--identity", choices=["real-person", "self"], default="real-person")
    c.add_argument("--subject", help="nom de la personne")
    c.add_argument("--consent-date", help="AAAA-MM-JJ")
    c.add_argument("--scope", help="usage autorisé")
    c.add_argument("--declared-by")
    c.add_argument("--evidence", help="justificatif (capture du message d'accord, PDF…)")
    c.set_defaults(fn=cmd_clone)
    v = csub.add_parser("convert", help="convertir un enregistrement dans une voix clonée")
    v.add_argument("--voice", required=True)
    g = v.add_mutually_exclusive_group(required=True)
    g.add_argument("--input", help="WAV à convertir")
    g.add_argument("--record", type=float, help="enregistrer N secondes au micro")
    v.add_argument("output", help="fichier de sortie (.wav, .ogg pour WhatsApp, .mp3)")
    v.set_defaults(fn=cmd_clone)

    p = sub.add_parser("watermark", help="tatouage AudioSeal : detect | embed")
    p.add_argument("action", choices=["detect", "embed"])
    p.add_argument("input")
    p.add_argument("output", nargs="?")
    p.set_defaults(fn=cmd_watermark)

    p = sub.add_parser("audit", help="registre d'audit : show | verify | export")
    p.add_argument("action", choices=["show", "verify", "export"])
    p.add_argument("output", nargs="?", help="fichier CSV (export)")
    p.add_argument("--last", type=int, default=30)
    p.set_defaults(fn=cmd_audit)

    p = sub.add_parser("control", help="piloter l'interface lancée (raccourcis clavier)")
    p.add_argument(
        "action",
        choices=["bypass", "call"],
        help="bypass : voix originale ↔ transformée ; call : Mode appel marche/arrêt",
    )
    p.set_defaults(fn=cmd_control)

    sub.add_parser("stop", help="arrêter l'instance en cours").set_defaults(fn=cmd_stop)
    return ap


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    setup_logging(get_paths().logs_dir, "DEBUG" if args.verbose else "WARNING", console=True)
    try:
        return int(args.fn(args) or 0)
    except VoxShiftError as exc:
        print(f"Erreur : {exc.user_message()}", file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        return 130


if __name__ == "__main__":
    sys.exit(main())
