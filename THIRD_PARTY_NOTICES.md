# Code tiers inclus

| Dossier | Origine | Licence | Modifications |
|---|---|---|---|
| `src/voxshift/voice_engine/engines/rvc/infer_pack/`, `rmvpe_net.py` | RVC-Project/Retrieval-based-Voice-Conversion-WebUI — © 2023 liujing04, 源文雨, Ftps | MIT (`infer_pack/LICENSE.RVC`) | imports relatifs, code d'entraînement (discriminateurs) et chemin DirectML retirés, banc de filtres mel réimplémenté sans librosa |
| `src/voxshift/voice_engine/engines/llvc/` | KoeAI/LLVC — © 2023 Koe AI | MIT (`llvc/LICENSE.LLVC`) | imports relatifs, `PositionalEncoding` de speechbrain remplacé par une classe équivalente |
| `src/voxshift/voice_engine/engines/openvoice/` | myshell-ai/OpenVoice — © 2024 MyShell.ai | MIT (`openvoice/LICENSE.OpenVoice`) | imports relatifs ; spectrogramme réécrit sans librosa |

Le raccord SOLA s'inspire de DDSP-SVC (yxlllc, MIT) via RVC.

Les extraits de démonstration (`assets/samples/`) proviennent de LibriSpeech et VOiCES (CC BY 4.0), voir
`assets/samples/README.md`.
