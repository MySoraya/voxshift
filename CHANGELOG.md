# Journal des versions

## 0.3.2
- Correction : l'installateur Linux signalait à tort `libpulse0` manquant (détection incompatible avec `pipefail`).
  Installation vérifiée de bout en bout dans un dossier vierge.
- Politique de sécurité (`SECURITY.md`), état du projet mis à jour.

## 0.3.1
- Windows : installateur `VoxShift-Setup` (sans droits administrateur), construit et vérifié sur une machine Windows.
- Données utilisateur séparées du programme sous Windows (`%LOCALAPPDATA%\VoxShift`).
- Raccourcis dans le menu et sur le Bureau sous Linux (`scripts/create_shortcuts.sh`).
- Correction : `stop` et `control` vérifient que le processus visé est bien VoxShift (numéro réattribué après un redémarrage).
- Correction : une commande ponctuelle n'efface plus le numéro de l'interface en cours.

## 0.3.0
- Mode anonymisation protégée : voix « Anonyme — IA » et « Anonyme — léger » (McAdams), paramètres aléatoires par session.
- Tatouage AudioSeal des fichiers produits (résiste à la compression Opus), vérification `voxshift-cli watermark detect`.
- Registre d'audit chaîné SHA-256 (`voxshift-cli audit show|verify|export`), consentements tracés.
- Chargeur de modèles à liste blanche pour les fichiers que `weights_only` ne relit pas.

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
