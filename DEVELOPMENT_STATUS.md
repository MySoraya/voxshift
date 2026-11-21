# État du développement — 2026-11-21

## Fonctionnel et vérifié
- Moteurs : LLVC (IA, temps réel CPU, mesuré), RVC v2 (IA, réel, trop lent ici), DSP (hauteur/formants/robot), voix originale.
- Tests automatisés : 46 réussis (`.venv/bin/python -m pytest`), dont conversion IA mesurée (RMVPE : 139 Hz → 274 Hz avec LLVC).
- Interface PySide6 : 5 écrans testés hors écran (offscreen).
- CLI : devices, voices, models, convert, bench, diagnostics, calibrate, run, test-route, vmic, import-voice, stop.
- Modèles téléchargés et vérifiés SHA-256 (licences MIT ; voix issues de VCTK / LibriSpeech, CC BY 4.0).

## Pas encore vérifié sur le vrai serveur audio (en attente d'accord)
- Création réelle du micro virtuel PipeWire (module-null-sink + module-remap-source) : testée uniquement avec un faux
  serveur pactl. À vérifier : `./.venv/bin/voxshift-cli test-route --voice naturel-feminin`, ou bouton « Activer ».
- Sélection du micro dans Chrome / appel WhatsApp Web réel.
- Stabilité sur plusieurs minutes avec Chrome en appel.

## Reste à faire
- Tests GUI pytest-qt et test d'intégration PipeWire (`VOXSHIFT_TEST_PIPEWIRE=1`) à écrire dans tests/integration.
- Documentation détaillée (docs/ARCHITECTURE.md, USER_GUIDE.md, WHATSAPP_WEB.md, MODELS_AND_LICENSES.md), THIRD_PARTY_NOTICES.md.
- requirements-lock.txt (pip freeze) pour une installation reproductible.
