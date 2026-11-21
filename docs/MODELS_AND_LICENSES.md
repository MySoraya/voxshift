# Modèles, évaluation et licences

Licences vérifiées le 2026-11-21 sur les fiches Hugging Face / GitHub. Aucun modèle n'a été entraîné depuis zéro.

## Modèles retenus

| Modèle | Usage dans VoxShift | Licence poids | Données d'origine | Taille |
|---|---|---|---|---|
| HuBERT base (format transformers, projet RVC) | contenu phonétique pour RVC | MIT | LibriSpeech (via HuBERT) | 189 Mo |
| RMVPE | estimation de hauteur robuste (RVC) | MIT | — | 181 Mo |
| Générateurs RVC v2 pré-entraînés 32/40/48 kHz | timbres Masculin, Grave, Robotique IA | MIT | VCTK (~50 h, CC BY 4.0) selon les auteurs RVC | 73-75 Mo |
| RVC v2 affiné « 8312 » 32 kHz (Koe AI) | Féminin haute fidélité, Aigu | MIT | LibriSpeech locutrice 8312 (CC BY 4.0) | 56 Mo |
| LLVC (Koe AI) | **voix IA en temps réel sur CPU** | MIT | LibriSpeech → locutrice 8312 | 39 Mo |
| OpenVoice V2 (MyShell) | clonage sans entraînement (fichiers) | MIT | — | 131 Mo |

Tous sont téléchargés uniquement sur action de l'utilisateur, vérifiés par SHA-256 (`config/models_manifest.yaml`)
et chargés avec `torch.load(weights_only=True)` : un fichier contenant du code est refusé (test automatique).

Attributions des corpus : *CSTR VCTK Corpus* — Yamagishi, Veaux, MacDonald (2019), CC BY 4.0 ;
*LibriSpeech* — Panayotov et al. (2015), CC BY 4.0. Les voix intégrées correspondent à des locuteurs anonymes de ces
corpus (aucune personne identifiable n'est imitée).

## Modèles évalués et écartés (mesures sur Ryzen 5 7520U, 3-4 threads)

| Modèle | Résultat | Décision |
|---|---|---|
| RVC v2 40k, PyTorch | 666 ms de calcul pour un bloc de 250 ms (RTF 2,7) | trop lent en direct : préécoute/fichiers, ou GPU |
| RVC v2 32k, PyTorch | RTF ≈ 1,6 (bloc 250 ms) ; décodeur seul ≈ 0,8-0,9 | idem |
| RVC v2 32k, ONNX Runtime | 267 ms contre 290 ms en PyTorch (−8 %) | gain insuffisant |
| OpenVoice V2 en flux | RTF 1,02-1,49 selon le bloc ; hors-ligne 0,69 | fichiers uniquement |
| StreamVC (Google) | pas de poids officiels publiés | non intégrable |
| Seed-VC | licence GPL-3.0, temps réel annoncé sur GPU | non retenu (licence, matériel) |
| kNN-VC | WavLM-Large (300 M paramètres), non conçu pour le flux | trop lourd pour ce CPU |

## Dépendances logicielles principales
PyTorch (BSD-3), NumPy/SciPy (BSD-3), PySide6 (LGPL-3.0, liaison dynamique non modifiée), PyYAML (MIT),
psutil (BSD-3), ONNX Runtime (MIT, optionnel), pytest (MIT). Code vendu : voir `THIRD_PARTY_NOTICES.md`.
