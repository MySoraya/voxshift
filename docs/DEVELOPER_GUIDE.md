# Guide du code

Ordre de lecture conseillé pour comprendre VoxShift en une heure.

## 1. Le chemin d'un échantillon audio
1. `audio/platforms.py` — l'interface `AudioPlatform` et ses deux implémentations (Linux PipeWire, Windows WASAPI).
2. `audio/capture.py` — `CaptureThread` lit le micro par fragments de 10 ms et remplit un `AudioRing`
   (tampon circulaire de `audio/stream.py`). Reconnexion avec délai croissant si le micro disparaît.
3. `audio/audio_pipeline.py` — le *worker* lit des blocs de la taille voulue par le moteur, applique passe-haut,
   réduction de bruit, porte de bruit, puis le moteur, puis le limiteur, et écrit dans les tampons de sortie.
4. `audio/playback.py` — `PlaybackThread` vide le tampon vers le micro virtuel ; pré-remplissage adaptatif.

## 2. Les moteurs de voix
- `voice_engine/base.py` — contrat `VoiceEngine.process(bloc) -> bloc` et `render_offline`.
- `voice_engine/converter.py` — moteur courant, échange à chaud dans un thread, repli si erreur ou surcharge.
- `voice_engine/registry.py` — liste des moteurs ; extensible par point d'entrée ou dossier `plugins/`.
- `engines/dsp.py` — vocodeur de phase : étirement temporel puis ré-échantillonnage, formants par enveloppe cepstrale.
- `engines/llvc/engine.py` — IA temps réel sur CPU, ré-échantillonnage en flux 48 ↔ 16 kHz.
- `engines/rvc/engine.py` — fenêtre glissante, HuBERT (`hubert.py`), hauteur RMVPE (`pitch.py`), synthèse partielle,
  raccord SOLA (`postprocessing.py`).

## 3. Le micro virtuel
- Linux : `audio/virtual_microphone.py` charge `module-null-sink` + `module-remap-source` via `audio/pactl.py`,
  mémorise l'état pour restaurer la configuration, et `LinuxPulsePlatform.enforce_capture_routing` évite la boucle.
- Windows : `audio/windows_backend.py` détecte le pilote VB-CABLE.

## 4. Services et interface
- `app/application.py` assemble tout (racine de composition) ; la CLI et l'interface l'utilisent de la même façon.
- `services/voice_service.py` — profils YAML, consentement, import, clonage ; `services/diagnostic_service.py`.
- `ui/` — une page par écran ; `ui/common.py` relaie les évènements vers le thread Qt et exécute les tâches longues
  hors du thread graphique (`run_async`).

## 5. Questions qu'on vous posera probablement
- *Pourquoi pas PortAudio sous Linux ?* Il faut un paquet système et il ne vise pas un nœud PipeWire par son nom.
- *Pourquoi l'IA tient-elle sans GPU ?* LLVC est un petit réseau causal (39 Mo) conçu pour le CPU ; mesuré à
  38 ms de calcul pour 80 ms d'audio. RVC, plus naturel, demande ~3 fois le temps réel sur ce CPU.
- *Comment évitez-vous les coupures ?* Tampons circulaires découplés, pré-remplissage adaptatif, repli automatique.
- *Comment sécurisez-vous les modèles ?* `torch.load(weights_only=True)` + SHA-256 (un fichier piégé est refusé).
