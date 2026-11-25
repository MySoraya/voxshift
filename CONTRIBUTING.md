# Contribuer

```bash
./scripts/install.sh --no-desktop          # environnement .venv + modèles
.venv/bin/pip install ruff pre-commit && .venv/bin/pre-commit install
.venv/bin/python -m pytest                  # tests (les tests IA/PipeWire sont ignorés si indisponibles)
VOXSHIFT_TEST_PIPEWIRE=1 .venv/bin/python -m pytest tests/integration/test_pipewire.py   # micro virtuel réel
```

Conventions :
- code formaté et vérifié par **ruff** (`ruff check`, `ruff format`) ; annotations de type partout ;
- identifiants en anglais, documentation et messages utilisateur en français ;
- toute affirmation de performance s'appuie sur une mesure (`voxshift-cli bench`) ;
- un nouveau moteur de voix = une sous-classe de `VoiceEngine` enregistrée dans le registre (voir docs/ARCHITECTURE.md) ;
- le code tiers vendu (RVC, LLVC, OpenVoice) n'est pas reformaté : il garde son style et sa licence d'origine.
