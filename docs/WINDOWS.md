# VoxShift sous Windows 10/11

> État : à chaque envoi du code, une machine Windows de GitHub lance les tests, construit l'application, vérifie que
> la fenêtre s'ouvre, fait une conversion IA réelle avec l'exécutable et compile l'installateur.
> **Pas encore validé sur un PC réel** : micro, VB-CABLE et appel WhatsApp (ces machines n'ont pas de carte son).

## Installation
1. Télécharger **`VoxShift-Setup-<version>.exe`** depuis la page *Releases* et l'ouvrir (pas besoin de droits
   administrateur). L'installateur n'est pas signé : si Windows affiche « Windows a protégé votre ordinateur »,
   comparer d'abord l'empreinte du fichier avec le `.sha256` fourni (`Get-FileHash fichier.exe` dans PowerShell),
   puis *Informations complémentaires* → *Exécuter quand même*.
2. Au premier lancement : **Bibliothèque vocale → Télécharger les modèles requis**.
3. Pour les appels, installer une fois **VB-CABLE** (gratuit, VB-Audio) : https://vb-audio.com/Cable/ → décompresser →
   clic droit sur `VBCABLE_Setup_x64.exe` → *Exécuter en tant qu'administrateur* → redémarrer Windows.
   Windows ne permet pas à une application de créer un micro sans pilote.

Réglages, modèles, journaux et registre d'audit : `%LOCALAPPDATA%\VoxShift` (conservés après une désinstallation).

Depuis le code source (développeurs) : Python 3.12, puis `scripts\install.ps1` et `scripts\start.bat`.

## Utilisation avec WhatsApp
1. VoxShift → **Activer la transformation** (ou Mode appel) : la voix transformée est envoyée dans « CABLE Input ».
2. WhatsApp Desktop : *Paramètres → Appels* (ou WhatsApp Web dans Chrome : `chrome://settings/content/microphone`) →
   micro **CABLE Output (VB-Audio Virtual Cable)**.
3. Appelez. Pour revenir à votre micro, rechoisissez-le dans WhatsApp/Chrome.

## Différences avec Linux
| | Linux | Windows |
|---|---|---|
| Micro virtuel | créé et supprimé automatiquement (PipeWire) | pilote VB-CABLE à installer une fois |
| Mode appel | choisit aussi le micro par défaut | le micro se choisit dans l'application (CABLE Output) |
| Audio | libpulse-simple | WASAPI via sounddevice (conversion de fréquence automatique) |
| Raccourcis `voxshift-cli control` | oui | non (utiliser l'icône de la barre des tâches) |
| Branchement à chaud | détecté automatiquement | bouton « Actualiser » dans Paramètres |
| GPU NVIDIA | PyTorch CUDA si présent | idem (installé automatiquement si `nvidia-smi` existe) |
