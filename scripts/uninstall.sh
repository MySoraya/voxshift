#!/usr/bin/env bash
# Désinstalle VoxShift : arrêt, suppression du micro virtuel, du raccourci et de l'environnement Python.
# Vos modèles (models/), vos voix importées et votre configuration ne sont supprimés que si vous le confirmez.
set -uo pipefail
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT"
ask() { read -r -p "$1 [o/N] " r; [[ "$r" =~ ^[oOyY] ]]; }

"$ROOT/scripts/stop.sh" || true
for m in $(LC_ALL=C pactl list short modules 2>/dev/null | awk '/voxshift_/ {print $1}'); do pactl unload-module "$m" || true; done
echo "Micro virtuel supprimé (s'il existait)."
rm -f "$HOME/.local/share/applications/voxshift.desktop" && echo "Raccourci supprimé."
rm -rf "$ROOT/.venv" "$ROOT/run" && echo "Environnement Python supprimé."
if ask "Supprimer aussi les modèles téléchargés et vos voix importées (models/) ?"; then rm -rf "$ROOT/models/base" "$ROOT/models/voices"; echo "Modèles supprimés."; fi
if ask "Supprimer vos réglages (config/user.yaml) et les journaux ?"; then rm -f "$ROOT/config/user.yaml"; rm -f "$ROOT"/logs/*.log*; echo "Réglages et journaux supprimés."; fi
echo "Désinstallation terminée. Le code source reste dans $ROOT (supprimez le dossier si vous le souhaitez)."
