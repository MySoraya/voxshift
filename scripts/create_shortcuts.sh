#!/usr/bin/env bash
# Crée (ou supprime avec --remove) les raccourcis VoxShift : menu des applications et Bureau.
set -euo pipefail
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
MENU="$HOME/.local/share/applications/voxshift.desktop"
DESK_DIR="$(xdg-user-dir DESKTOP 2>/dev/null || echo "$HOME/Desktop")"
DESK="$DESK_DIR/voxshift.desktop"

if [ "${1:-}" = "--remove" ]; then
  rm -f "$MENU" "$DESK"; echo "Raccourcis supprimés."; exit 0
fi

mkdir -p "$(dirname "$MENU")"
cat > "$MENU" <<DESKTOP
[Desktop Entry]
Type=Application
Name=VoxShift
Comment=Transformation vocale en temps réel (micro virtuel)
Exec="$ROOT/scripts/start.sh"
Icon=$ROOT/assets/voxshift.svg
Terminal=false
Categories=AudioVideo;Audio;
StartupWMClass=voxshift
Actions=call;bypass;

[Desktop Action call]
Name=Mode appel (marche/arrêt)
Exec="$ROOT/.venv/bin/voxshift-cli" control call

[Desktop Action bypass]
Name=Voix originale / transformée
Exec="$ROOT/.venv/bin/voxshift-cli" control bypass
DESKTOP
echo "Menu des applications : $MENU"

# Pas de copie si le dossier Bureau n'existe pas ou est désactivé (xdg-user-dir renvoie alors $HOME)
if [ -d "$DESK_DIR" ] && [ "$(readlink -f "$DESK_DIR")" != "$(readlink -f "$HOME")" ]; then
  cp "$MENU" "$DESK" && chmod +x "$DESK"
  # GNOME n'ouvre une icône du Bureau que si elle est marquée « de confiance »
  # (environnement propre : le terminal snap de VS Code perturbe gio)
  env -i HOME="$HOME" PATH=/usr/bin:/bin XDG_RUNTIME_DIR="${XDG_RUNTIME_DIR:-}" \
    DBUS_SESSION_BUS_ADDRESS="${DBUS_SESSION_BUS_ADDRESS:-}" \
    gio set "$DESK" metadata::trusted true 2>/dev/null \
    || echo "Au premier lancement : clic droit sur l'icône du Bureau → « Autoriser le lancement »."
  echo "Bureau : $DESK"
fi
command -v update-desktop-database >/dev/null && update-desktop-database "$(dirname "$MENU")" 2>/dev/null || true
