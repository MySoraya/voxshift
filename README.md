# VoxShift

**Transformation de la voix par IA en temps réel, dans vos appels — sur un simple portable, sans carte graphique.**

VoxShift capture votre micro, transforme la voix (IA ou traitement du signal) et la diffuse dans un micro virtuel
« VoxShift Microphone » que WhatsApp Web, Google Meet ou Discord utilisent comme un micro ordinaire.
Tout reste sur votre machine : pas de cloud, pas de compte, aucun enregistrement.

![Tableau de bord de VoxShift](communication/capture_tableau_de_bord.png)

| | |
|---|---|
| 🎙️ Micro virtuel automatique | créé, utilisé et supprimé par l'application (PipeWire) ; VB-CABLE sous Windows |
| ⚡ IA temps réel sur CPU | LLVC : 38 ms de calcul pour 80 ms d'audio (Ryzen 5 7520U, mesuré) |
| 📞 Mode appel | un clic : micro prêt pour Chrome, micro d'origine restauré à l'arrêt |
| 🔇 Réduction de bruit | ≈ −10 dB de bruit de fond, voix préservée |
| 🤝 Clonage avec consentement | fiche de consentement obligatoire, seule l'empreinte vocale est conservée |
| 🕶️ Anonymisation protégée | voix anonymisées, tatouage AudioSeal des fichiers, registre d'audit infalsifiable ([détails](docs/ANONYMISATION.md)) |
| 🔒 Modèles sécurisés | `weights_only` + SHA-256, fichiers piégés refusés |

## Installation sous Windows
Télécharger `VoxShift-Setup-<version>.exe` (page *Releases*) et l'ouvrir : pas de droits administrateur. Pour les
appels, installer aussi VB-CABLE. Guide et limites : [docs/WINDOWS.md](docs/WINDOWS.md).

## Installation sous Linux (un seul fichier)
```bash
chmod +x VoxShift-0.3.2-installer.run && ./VoxShift-0.3.2-installer.run   # installe dans ~/VoxShift, sans sudo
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
* [État du projet](DEVELOPMENT_STATUS.md) · [Sécurité](SECURITY.md) · [Contribuer](CONTRIBUTING.md)

## Tests
```bash
.venv/bin/python -m pytest                          # tests unitaires, audio, IA et interface
# micro virtuel sur le vrai serveur audio (crée puis supprime un micro temporaire) :
VOXSHIFT_TEST_PIPEWIRE=1 .venv/bin/python -m pytest tests/integration/test_pipewire.py   # micro virtuel réel (temporaire)
```

## Remerciements
VoxShift s'appuie sur des projets open source sous licence MIT : [LLVC](https://github.com/KoeAI/LLVC) (Koe AI),
[RVC](https://github.com/RVC-Project/Retrieval-based-Voice-Conversion-WebUI), RMVPE, HuBERT,
[OpenVoice](https://github.com/myshell-ai/OpenVoice) (MyShell), [Applio](https://github.com/IAHispano/Applio) ;
corpus VCTK et LibriSpeech (CC BY 4.0). Détails : [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md),
[docs/MODELS_AND_LICENSES.md](docs/MODELS_AND_LICENSES.md).

## Licence
[MIT](LICENSE). Le code tiers inclus garde sa licence d'origine (MIT).

Usage responsable : n'utilisez jamais une voix pour vous faire passer pour quelqu'un ni pour tromper un interlocuteur.
