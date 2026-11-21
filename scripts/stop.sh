#!/usr/bin/env bash
# Arrête VoxShift proprement (flux audio fermés, micro virtuel supprimé, configuration audio restaurée).
set -uo pipefail
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
VENV="$ROOT/.venv"
PIDF="$ROOT/run/voxshift.pid"
export VOXSHIFT_HOME="$ROOT"

if [ -f "$PIDF" ]; then
  PID="$(cat "$PIDF")"
  if kill -0 "$PID" 2>/dev/null; then
    kill -TERM "$PID"
    for _ in $(seq 1 50); do kill -0 "$PID" 2>/dev/null || break; sleep 0.1; done
    if kill -0 "$PID" 2>/dev/null; then
      echo "Arrêt forcé (pid $PID)"; kill -KILL "$PID" 2>/dev/null || true
    fi
    echo "VoxShift arrêté."
  else
    echo "Aucune instance active (pid obsolète)."
  fi
  rm -f "$PIDF"
else
  echo "Aucune instance VoxShift en cours."
fi
# Filet de sécurité : supprime un micro virtuel resté après un arrêt brutal
if [ -x "$VENV/bin/voxshift-cli" ] && pactl list short modules 2>/dev/null | grep -q "voxshift_"; then
  "$VENV/bin/voxshift-cli" vmic remove
fi
