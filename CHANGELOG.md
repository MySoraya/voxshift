# Journal des versions

## 0.2.0
- Mode appel en un clic (micro virtuel choisi par défaut, micro d'origine restauré à l'arrêt).
- Réduction de bruit spectrale en flux avant la conversion.
- Hauteur de voix avant/après sur le tableau de bord ; icône de barre système ; commandes `voxshift-cli control`.
- Voix IA basse latence (blocs de 60 ms).
- Clonage de timbre sans entraînement (OpenVoice V2) avec consentement obligatoire ; export Opus.
- Portage Windows (WASAPI + VB-CABLE), abstraction `AudioPlatform`.
- Carnet d'entraînement RVC pour GPU gratuit (Kaggle, Applio 3.7.2).
- Installateur Linux auto-extractible, archive Windows.

## 0.1.0
- Pipeline temps réel, micro virtuel PipeWire, moteurs LLVC, RVC v2, DSP ; interface PySide6 ; CLI ; diagnostic.
