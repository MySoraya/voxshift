# VoxShift sous Windows 10/11

> État : **portage écrit mais pas encore testé sur un vrai PC Windows** (développé et testé sous Linux, avec des
> tests automatisés simulant l'audio Windows). Le premier essai réel est à faire avant toute annonce publique.

## Installation
1. **Python 3.12** depuis python.org (cocher « Add python.exe to PATH »).
2. **VB-CABLE** (câble audio virtuel, gratuit, VB-Audio) : https://vb-audio.com/Cable/ → décompresser →
   clic droit sur `VBCABLE_Setup_x64.exe` → *Exécuter en tant qu'administrateur* → redémarrer Windows.
   Windows ne permet pas à une application de créer un micro sans pilote : Voicemod, w-okada ou RVC utilisent
   aussi un pilote de ce type.
3. Dans le dossier VoxShift : clic droit sur `scripts\install.ps1` → *Exécuter avec PowerShell*.
4. Lancer : raccourci **VoxShift** du Bureau (ou `scripts\start.bat`).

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
