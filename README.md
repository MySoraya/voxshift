# VoxShift

Transformation vocale en temps réel pour Ubuntu (PipeWire/PulseAudio). VoxShift capture votre micro,
transforme la voix (IA ou DSP) et l'envoie dans un **micro virtuel « VoxShift Microphone »**,
que vous sélectionnez dans Chrome pour WhatsApp Web (ou toute autre application).

## Installation sous Windows
Voir [docs/WINDOWS.md](docs/WINDOWS.md) : archive `VoxShift-0.2.0-windows.zip`, pilote VB-CABLE, `scripts\install.ps1`
(portage écrit et testé par simulation, pas encore sur un vrai PC Windows).

## Installation sous Linux (un seul fichier)
```bash
chmod +x VoxShift-0.2.0-installer.run && ./VoxShift-0.2.0-installer.run   # installe dans ~/VoxShift, sans sudo
```
Le fichier (≈ 180 Ko) contient l'application ; PyTorch et les modèles IA (≈ 900 Mo) sont téléchargés pendant
l'installation, avec reprise automatique et vérification SHA-256. Construire ce fichier : `./packaging/build_installer.sh`.
Entraîner une voix sur GPU gratuit : `notebooks/VoxShift_entrainement_RVC_Kaggle.ipynb`.

## Démarrage rapide
```bash
cd ~/Projects/voxshift
./scripts/install.sh          # première fois (déjà fait sur cette machine)
./scripts/start.sh --foreground   # interface graphique
```
1. **Tableau de bord → « 📞 Mode appel »** : le micro virtuel est créé **et** choisi par défaut, Chrome l'utilise
   sans aucun réglage (votre micro habituel est rendu au système à l'arrêt). Rien n'est enregistré.
2. **Chrome** → web.whatsapp.com → rechargez la page (F5). Sans Mode appel : choisissez **VoxShift Microphone**
   dans `chrome://settings/content/microphone`.
3. Lancez l'appel. « Voix originale » rebascule instantanément sur votre vraie voix.
4. Fermer VoxShift (ou `./scripts/stop.sh`) supprime le micro virtuel et restaure la configuration audio.

Tests sans WhatsApp : Studio vocal (enregistrer 6 s, écouter original/transformé, s'écouter au casque) ou
`./.venv/bin/voxshift-cli test-route --voice naturel-feminin` (test complet du micro virtuel).

## Confort d'utilisation
* **Réduction de bruit** avant la conversion (≈ −10 dB de bruit de fond mesurés, voix au même niveau) — Paramètres.
* **Hauteur de voix en direct** (avant → après) sur le tableau de bord.
* **Icône dans la barre du haut** : Mode appel, voix originale, changement de voix, sans ouvrir la fenêtre.
* **Raccourcis clavier** (Ubuntu → Paramètres → Clavier → Raccourcis personnalisés) :
  `~/Projects/voxshift/.venv/bin/voxshift-cli control bypass` (voix originale ↔ transformée) et
  `~/Projects/voxshift/.venv/bin/voxshift-cli control call` (Mode appel marche/arrêt).
* **Voix « IA basse latence »** : blocs de 60 ms, ≈ 40 ms de moins, un peu plus de calcul.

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

## Cloner une voix (avec consentement)
Bibliothèque vocale → **Cloner une voix…** : la personne parle ~30 s au micro, vous remplissez la fiche de
consentement, VoxShift ne garde que son empreinte vocale (256 nombres). Ensuite **Convertir un enregistrement…**
transforme vos messages dans sa voix (export `.ogg` pour WhatsApp). Sur cet ordinateur sans GPU, une voix clonée
sert aux fichiers et messages, **pas aux appels en direct** (calcul 1 à 1,5× trop lent en flux, mesuré).

## Documentation
* [Guide utilisateur](docs/USER_GUIDE.md) · [WhatsApp Web et limites Linux](docs/WHATSAPP_WEB.md)
* [Architecture technique](docs/ARCHITECTURE.md) · [Performances mesurées](docs/PERFORMANCE.md)
* [Modèles, évaluation et licences](docs/MODELS_AND_LICENSES.md) · [Code tiers](THIRD_PARTY_NOTICES.md)
* [État du développement](DEVELOPMENT_STATUS.md)

## Tests
```bash
.venv/bin/python -m pytest                          # 58 tests (unitaires, audio, IA, interface)
# + 2 tests sur le vrai PipeWire (réussis le 2026-11-21) :
VOXSHIFT_TEST_PIPEWIRE=1 .venv/bin/python -m pytest tests/integration/test_pipewire.py   # micro virtuel réel (temporaire)
```
