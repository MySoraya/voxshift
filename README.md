# VoxShift

Transformation vocale en temps réel pour Ubuntu (PipeWire/PulseAudio). VoxShift capture votre micro,
transforme la voix (IA ou DSP) et l'envoie dans un **micro virtuel « VoxShift Microphone »**,
que vous sélectionnez dans Chrome pour WhatsApp Web (ou toute autre application).

## Démarrage rapide
```bash
cd ~/Projects/voxshift
./scripts/install.sh          # première fois (déjà fait sur cette machine)
./scripts/start.sh --foreground   # interface graphique
```
1. **Tableau de bord → « Activer la transformation »** (le micro virtuel est créé, rien n'est enregistré).
2. **Chrome** → web.whatsapp.com → icône à gauche de l'adresse → Paramètres du site → Micro : **VoxShift Microphone**
   (ou `chrome://settings/content/microphone`). Rechargez la page si le micro n'apparaît pas.
3. Lancez l'appel. « Voix originale » rebascule instantanément sur votre vraie voix.
4. Fermer VoxShift (ou `./scripts/stop.sh`) supprime le micro virtuel et restaure la configuration audio.

Tests sans WhatsApp : Studio vocal (enregistrer 6 s, écouter original/transformé, s'écouter au casque) ou
`./.venv/bin/voxshift-cli test-route --voice naturel-feminin` (test complet du micro virtuel).

## Voix et performances mesurées sur cette machine (Ryzen 5 7520U, sans GPU)
| Voix | Moteur | Temps réel ici | Calcul p50 / p95 par bloc | Latence estimée |
|---|---|---|---|---|
| Féminin naturel — IA temps réel | LLVC (IA) | **oui** (bloc 80 ms) | 30 / 38 ms | ≈ 240 ms |
| Féminin / Masculin / Grave / Aigu — DSP | DSP (non-IA) | oui (bloc 40 ms) | 3 / 3 ms | ≈ 175 ms |
| Robotique | DSP (non-IA) | oui | 1 / 1 ms | ≈ 175 ms |
| Féminin haute fidélité, Masculin, Grave, Aigu, Robotique — RVC | RVC v2 (IA) | **non** (×3 trop lent) | 689 / 745 ms pour 250 ms | — |

Les voix RVC sont les plus naturelles mais exigent un GPU (ou le mode distant `voxshift-server`) pour le temps réel ;
ici elles servent à la préécoute et à la conversion de fichiers (`voxshift-cli convert`). Si une voix RVC est activée
en direct, VoxShift détecte la surcharge et bascule automatiquement (et visiblement) sur LLVC puis DSP.

Voir `DEVELOPMENT_STATUS.md` pour l'état détaillé, les limites et la suite.
