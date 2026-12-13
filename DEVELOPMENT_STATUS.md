# État du projet — version 0.3.2

## Vérifié
- **Linux (Ubuntu 24.04, PipeWire 1.0.5)** : appel WhatsApp Web réel avec la voix transformée ; micro virtuel testé
  sur le vrai serveur audio (création, transmission, suppression, configuration restaurée).
- **Windows** (machines de GitHub, à chaque envoi) : tests, construction, ouverture de la fenêtre, conversion IA réelle
  avec l'exécutable, compilation de l'installateur.
- **Moteurs** : LLVC temps réel sur CPU (p95 38 ms / bloc 80 ms), DSP, anonymisation IA et McAdams, RVC v2 et
  OpenVoice V2 (fichiers sur CPU), tatouage AudioSeal (résiste à Opus 32 kbit/s), registre d'audit chaîné.
- Tests automatisés : unitaires, audio, IA (modèles réels), interface hors écran, PipeWire réel (sur accord).

## Reste à valider
- Windows sur un vrai PC : micro, VB-CABLE, appel WhatsApp.
- Stabilité sur une longue durée (appel de plus de 30 minutes avec Chrome actif).
- Qualité perçue (écoute par plusieurs personnes) ; l'anonymisation est mesurée avec un encodeur de timbre, pas un
  système professionnel d'identification du locuteur.

## Pistes
- Intégration centres d'appels (softphones SIP, voix de marque, console multi-postes).
- Détection de voix synthétiques (lutte contre la fraude).
- Interface en anglais et en haoussa.
