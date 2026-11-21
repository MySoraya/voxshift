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

if [ -f "$RUN/voxshift.pid" ] && kill -0 "$(cat "$RUN/voxshift.pid")" 2>/dev/null; then
  echo "VoxShift est déjà en cours d'exécution (pid $(cat "$RUN/voxshift.pid"))."; exit 0
fi

# Environnement propre si lancé depuis une application snap (ex. VS Code snap) :
# les variables GTK/GIO de la snap font planter certaines bibliothèques graphiques.
if [ -n "${SNAP:-}" ]; then
  for v in GTK_PATH GTK_EXE_PREFIX GIO_MODULE_DIR GSETTINGS_SCHEMA_DIR LOCPATH GDK_PIXBUF_MODULE_FILE GTK_IM_MODULE_FILE \
           XDG_DATA_HOME XDG_CONFIG_HOME SNAP SNAP_NAME SNAP_REVISION; do unset "$v"; done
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
