# Architecture technique

## Vue d'ensemble

```
 micro physique ──▶ CaptureThread ──▶ [AudioRing] ──▶ worker ──▶ passe-haut ▸ porte de bruit ▸ VoiceConverter ▸ limiteur
 (libpulse-simple)     10 ms                         blocs du moteur                     │ moteur courant            │
                                                                                         │ (échange à chaud,         ├─▶ [AudioRing] ─▶ PlaybackThread ─▶ voxshift_sink
                                                                                         │  repli automatique)       │                                     │ .monitor
                                                                                         ▼                           │                                     ▼
                                                                   passthrough · dsp · llvc · rvc · remote           │                       voxshift_mic (module-remap-source)
                                                                                                                     │                                     │
                                                                                                                     └─▶ [AudioRing] ─▶ écoute (casque)     ▼
                                                                                                                                                 Chrome / WhatsApp Web
```

Le code est dans `src/voxshift/` :

| Paquet | Rôle |
|---|---|
| `core/` | chemins (`paths.py`), bus d'évènements thread-safe (`events.py`), exceptions avec pistes de résolution, journalisation sans données audio (`logging.py`) |
| `app/` | configuration typée et validée (`config.py`), racine de composition (`application.py`), interface graphique (`main.py`), CLI (`cli.py`) |
| `audio/` | liaison ctypes `libpulse-simple` (`pulse_simple.py`), `pactl` (`pactl.py`), inventaire et branchement à chaud (`devices.py`), micro virtuel (`virtual_microphone.py`), tampons (`stream.py`), capture/lecture avec reconnexion, pipeline, E/S WAV/Opus |
| `voice_engine/` | interface des moteurs (`base.py`), registre extensible (`registry.py`), convertisseur (`converter.py`), DSP partagé, pré/post-traitements, chargement sûr et gestion des modèles |
| `voice_engine/engines/` | `dsp.py`, `llvc/`, `rvc/`, `openvoice/`, `remote.py` |
| `services/` | périphériques, voix (profils, consentement, import, clonage), diagnostic, performances |
| `remote/` | protocole binaire et serveur d'inférence `voxshift-server` |
| `ui/` | PySide6 : tableau de bord, bibliothèque, studio, paramètres, diagnostic |

## Choix techniques et alternatives retenues

| Besoin | Choix | Pourquoi |
|---|---|---|
| E/S audio | `libpulse-simple` via ctypes | `sounddevice` exige PortAudio (absent, paquet système) et ne désigne pas un périphérique PipeWire par son nom. L'API simple de PulseAudio est servie par `pipewire-pulse` et existe aussi sous PulseAudio. Aucun sudo. |
| Inventaire | sortie texte de `pactl` (`LC_ALL=C.UTF-8`) | la sortie JSON de pactl 16.1 remplace les chaînes non-ASCII par `(null)` |
| Micro virtuel | `module-null-sink` + `module-remap-source` | une vraie *source* (pas un « monitor ») : visible par Chrome ; non persistant ; réversible |
| HuBERT | implémentation locale (~150 lignes) sur les poids *transformers* du projet RVC | fairseq ne s'installe pas sous Python 3.12 ; transformers est lourd ; poids vérifiés en chargement strict |
| RVC | code d'inférence vendu (MIT) avec synthèse partielle `skip_head/return_length` | algorithme temps réel officiel ; la qualité la plus naturelle |
| IA temps réel CPU | LLVC (MIT) | seul modèle mesuré sous le temps réel sur ce CPU (RTF 0,40) |
| Clonage | OpenVoice V2 (MIT) | sans entraînement ; trop lent pour le direct ici (mesuré), utilisé pour les fichiers |
| ONNX Runtime | installé, non utilisé par défaut | gain mesuré de seulement 8 % sur le décodeur RVC |

## Temps réel

* Fragments de capture de 10 ms ; le worker lit des blocs de la taille demandée par le moteur courant
  (RVC 250 ms, LLVC 80 ms, DSP 40 ms) — la taille peut changer à chaud lors d'un changement de voix.
* **RVC** : fenêtre glissante `contexte + fondu + recherche + bloc`, HuBERT sur toute la fenêtre, F0 (RMVPE) sur la fin,
  cache de hauteur, synthèse partielle, ré-application de l'enveloppe d'intensité d'origine (`rms_mix_rate`) puis
  raccord SOLA. Le silence complet court-circuite l'IA (économie CPU).
* **LLVC** : ré-échantillonnage en flux 48 ↔ 16 kHz par filtres RIF à état (aucune discontinuité), tranches de 39 ms
  avec tampons de contexte causaux, suivi d'intensité lissé.
* **DSP** : vocodeur de phase (étirement temporel cohérent par bin, pas d'analyse N/8) puis ré-échantillonnage
  fractionnaire ; enveloppe spectrale cepstrale pré-déformée pour garder ou déplacer les formants.
* **Tampons** : la lecture redémarre après un pré-remplissage ; à chaque sous-alimentation, la marge augmente de 20 ms
  (adaptatif). Le convertisseur mesure p50/p95 du calcul et bascule sur un moteur de repli si le budget est dépassé
  pendant 4 s (bandeau visible).
* **Arrêt propre** : capture → worker → sorties ; à la fermeture, suppression du micro virtuel et restauration des
  périphériques par défaut (état mémorisé dans `run/vmic_state.json`, nettoyage des modules orphelins).

## Extensibilité

Un nouveau moteur s'ajoute sans modifier l'application : sous-classe de `VoiceEngine` déclarée par un point d'entrée
`voxshift.engines` ou déposée dans `plugins/` avec une fonction `register(registry)`. Une nouvelle voix = un fichier
YAML dans `config/voices/` (intégrée) ou `models/voices/<id>/profile.yaml` (utilisateur).

## Mode distant

`voxshift-server` (TCP, TLS optionnel, jeton obligatoire ≥ 12 caractères) exécute le moteur RVC sur une machine GPU.
Le client `RemoteEngine` envoie des blocs float32 et reçoit les blocs convertis. Refusé tant que
`privacy.allow_remote_audio` n'est pas activé explicitement (case + confirmation dans l'interface).
