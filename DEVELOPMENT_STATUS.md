# État du développement — 2026-11-21

## Opérationnel et vérifié (57 tests automatisés réussis, dont 2 sur le vrai PipeWire)
- **Moteurs** : LLVC (IA, temps réel sur ce CPU : p95 38 ms / bloc 80 ms), RVC v2 (IA réelle, trop lente ici en
  direct : RTF 3), DSP (hauteur/formants/robot, vérifié au demi-ton près), voix originale, mode distant (testé en local).
- **Clonage sans entraînement** (OpenVoice V2) : consentement obligatoire, seule l'empreinte est stockée,
  similarité mesurée 0,65 → 0,83, export Opus pour WhatsApp. Fichiers et messages uniquement sur ce matériel.
- **Interface** PySide6 : tableau de bord, bibliothèque (préécoute, sélection, import, clonage, conversion, modèles),
  studio, paramètres, diagnostic — tests pytest-qt hors écran.
- **Audio** : capture/lecture libpulse-simple, inventaire pactl, branchement à chaud, reconnexion, tampons adaptatifs,
  bypass sans coupure, arrêt propre ; **micro virtuel vérifié sur le vrai PipeWire** : vraie source visible par
  Chrome, transmission de la voix transformée (DSP et IA LLVC), suppression et restauration exacte de la configuration.
  Bogue trouvé et corrigé lors de ce test : propriétés de module mal entourées de guillemets (coupées au premier
  espace) qui rendaient `pactl list` inutilisable ; nettoyage rendu indépendant du listing.
- **Sécurité** : chargement `weights_only` (pickle malveillant refusé, testé), SHA-256, journaux sans audio,
  aucun envoi distant sans accord explicite (testé), consentement pour les voix de personnes réelles (testé).
- **Scripts** : install, uninstall, start, stop, diagnostics ; CLI complète ; documentation dans `docs/`.

## Non vérifié faute d'accord ou de matériel
- **Appel WhatsApp Web réel** et stabilité sur plusieurs minutes avec Chrome en appel.
- **GPU** : aucun disponible ; le mode distant et l'installation CUDA ne sont pas testés sur un vrai GPU.

## Limites restantes
- Sans GPU, une seule voix IA en direct (LLVC, féminine) ; les autres voix en direct sont DSP.
- Voix clonée : fichiers uniquement sur ce portable ; en direct il faut une machine plus puissante (mode distant).
- Pas d'entraînement RVC intégré (estimé 1 à 3 h sur ce CPU, non mesuré).

## Où reprendre
1. Appel réel WhatsApp Web, mesure `test-route` (latence de bout en bout), essai de 10 minutes.
2. Option : pipeline d'entraînement RVC (fine-tuning) + serveur GPU pour le direct.
