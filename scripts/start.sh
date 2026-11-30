#!/usr/bin/env bash
# Démarre VoxShift.
#   ./scripts/start.sh                      interface graphique (en arrière-plan)
#   ./scripts/start.sh --foreground         interface au premier plan (journaux dans le terminal)
#   ./scripts/start.sh --headless [--voice ID] [--monitor]   traitement sans interface
#   ./scripts/start.sh --download-models    télécharge les modèles requis puis quitte
set -euo pipefail
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
VENV="$ROOT/.venv"
RUN="$ROOT/run"; mkdir -p "$RUN" "$ROOT/logs"
[ -x "$VENV/bin/python" ] || { echo "VoxShift n'est pas installé : ./scripts/install.sh"; exit 1; }

# Vrai seulement si le numéro désigne bien VoxShift (il peut avoir été réattribué après un redémarrage)
is_voxshift() { [ -r "/proc/$1/cmdline" ] && tr '\0' '\n' < "/proc/$1/cmdline" | head -3 | grep -qE '(^|/)voxshift(-cli)?$'; }

if [ -f "$RUN/voxshift.pid" ] && is_voxshift "$(cat "$RUN/voxshift.pid")"; then
  echo "VoxShift est déjà en cours d'exécution (pid $(cat "$RUN/voxshift.pid"))."; exit 0
fi

# Environnement propre si lancé depuis une application snap (ex. terminal de VS Code snap) : ses variables
# (XDG_DATA_DIRS, GSETTINGS_SCHEMA_DIR, GTK_*…) font planter GLib (« Settings schema … antialiasing »).
# On relance le script dans un environnement minimal de la session graphique.
if [ -n "${SNAP:-}" ] && [ -z "${VOXSHIFT_CLEAN_ENV:-}" ]; then
  exec env -i VOXSHIFT_CLEAN_ENV=1 HOME="$HOME" USER="${USER:-}" LOGNAME="${LOGNAME:-}" SHELL="${SHELL:-/bin/bash}" \
    PATH="/usr/local/bin:/usr/bin:/bin" LANG="${LANG:-fr_FR.UTF-8}" \
    DISPLAY="${DISPLAY:-}" WAYLAND_DISPLAY="${WAYLAND_DISPLAY:-}" XDG_RUNTIME_DIR="${XDG_RUNTIME_DIR:-}" \
    DBUS_SESSION_BUS_ADDRESS="${DBUS_SESSION_BUS_ADDRESS:-}" XDG_SESSION_TYPE="${XDG_SESSION_TYPE:-}" \
    XDG_CURRENT_DESKTOP="${XDG_CURRENT_DESKTOP:-}" XAUTHORITY="${XAUTHORITY:-}" \
    "$0" "$@"
fi
export VOXSHIFT_HOME="$ROOT"

case "${1:-}" in
  --download-models) exec "$VENV/bin/voxshift-cli" models download ;;
  --headless) shift; exec "$VENV/bin/voxshift-cli" run "$@" ;;
  --foreground) exec "$VENV/bin/voxshift" ;;
  *)
    nohup "$VENV/bin/voxshift" >>"$ROOT/logs/gui-stdout.log" 2>&1 &
    echo "VoxShift démarré (pid $!). Journaux : $ROOT/logs/voxshift.log"
    ;;
esac
