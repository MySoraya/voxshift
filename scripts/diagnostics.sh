#!/usr/bin/env bash
# Rapport de diagnostic complet (aucune donnée audio). Écrit dans logs/diagnostic-<date>.txt
#   ./scripts/diagnostics.sh [--verify-models] [--test-vmic]
set -uo pipefail
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
VENV="$ROOT/.venv"
OUT="$ROOT/logs/diagnostic-$(date +%Y%m%d-%H%M%S).txt"
mkdir -p "$ROOT/logs"
export VOXSHIFT_HOME="$ROOT"
{
  echo "=== VoxShift — diagnostic $(date -Iseconds) ==="
  echo; echo "--- Système"; (. /etc/os-release; echo "$PRETTY_NAME"); uname -r
  LC_ALL=C lscpu | grep -E "Model name|^CPU\(s\)"; free -h | head -2
  echo; echo "--- GPU"; lspci 2>/dev/null | grep -iE "vga|3d" ; command -v nvidia-smi >/dev/null && nvidia-smi --query-gpu=name,driver_version,memory.total --format=csv || echo "nvidia-smi absent"
  echo; echo "--- Serveur audio"; LC_ALL=C.UTF-8 pactl info 2>&1 | grep -E "Server|Default"
  for u in pipewire pipewire-pulse wireplumber; do echo "$u: $(systemctl --user is-active $u 2>/dev/null)"; done
  echo; echo "--- Sources"; LC_ALL=C.UTF-8 pactl list short sources 2>&1
  echo; echo "--- Sinks"; LC_ALL=C.UTF-8 pactl list short sinks 2>&1
  echo; echo "--- Modules VoxShift"; LC_ALL=C.UTF-8 pactl list short modules 2>&1 | grep voxshift_ || echo "aucun"
  echo
  if [ -x "$VENV/bin/voxshift-cli" ]; then
    "$VENV/bin/voxshift-cli" diagnostics "$@"
  else
    echo "VoxShift non installé (.venv absent) : ./scripts/install.sh"
  fi
  echo; echo "--- Dernières erreurs du journal"; grep -E " (ERROR|CRITICAL|WARNING) " "$ROOT/logs/voxshift.log" 2>/dev/null | tail -30 || echo "aucune"
} 2>&1 | tee "$OUT"
echo; echo "Rapport enregistré : $OUT"
