#!/usr/bin/env bash
# Arrête VoxShift proprement (flux audio fermés, micro virtuel supprimé, configuration audio restaurée).
set -uo pipefail
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
VENV="$ROOT/.venv"
PIDF="$ROOT/run/voxshift.pid"
export VOXSHIFT_HOME="$ROOT"

# Vrai seulement si le numéro désigne bien VoxShift (il peut avoir été réattribué après un redémarrage)
is_voxshift() { [ -r "/proc/$1/cmdline" ] && tr '\0' '\n' < "/proc/$1/cmdline" | head -3 | grep -qE '(^|/)voxshift(-cli)?$'; }

if [ -f "$PIDF" ]; then
  PID="$(cat "$PIDF")"
  if is_voxshift "$PID"; then
    kill -TERM "$PID"
    for _ in $(seq 1 50); do is_voxshift "$PID" || break; sleep 0.1; done
    if is_voxshift "$PID"; then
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
if [ -x "$VENV/bin/voxshift-cli" ] && grep -q "voxshift_" <<< "$(pactl list short modules 2>/dev/null)"; then
  "$VENV/bin/voxshift-cli" vmic remove
fi
