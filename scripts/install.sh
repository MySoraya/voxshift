#!/usr/bin/env bash
# Installation de VoxShift (utilisateur courant, sans privilèges).
#
#   ./scripts/install.sh            installation interactive
#   ./scripts/install.sh --yes      répond « oui » aux questions non sensibles (modèles, raccourci)
#   ./scripts/install.sh --no-models --no-desktop --skip-vmic-test
#
# Ne fait JAMAIS d'opération système sans votre accord : aucun pilote n'est
# installé ; les paquets apt manquants sont listés et installés seulement si
# vous l'acceptez explicitement (sudo vous demandera votre mot de passe).
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT"
VENV="$ROOT/.venv"
YES=0; MODELS=1; DESKTOP=1; VMIC_TEST=1
for a in "$@"; do
  case "$a" in
    --yes|-y) YES=1 ;;
    --no-models) MODELS=0 ;;
    --no-desktop) DESKTOP=0 ;;
    --skip-vmic-test) VMIC_TEST=0 ;;
    -h|--help) sed -n '2,12p' "$0"; exit 0 ;;
  esac
done

bold() { printf '\033[1m%s\033[0m\n' "$*"; }
ok()   { printf '  \033[32m✔\033[0m %s\n' "$*"; }
warn() { printf '  \033[33m⚠\033[0m %s\n' "$*"; }
err()  { printf '  \033[31m✖\033[0m %s\n' "$*"; }
ask()  { # ask "question" -> 0 si oui
  if [ "$YES" = 1 ]; then return 0; fi
  read -r -p "  $1 [o/N] " r; [[ "$r" =~ ^[oOyY] ]]
}
retry() { local n=0; until "$@"; do n=$((n+1)); [ $n -ge 8 ] && return 1; warn "nouvel essai ($n/8) dans 5 s…"; sleep 5; done; }

bold "1/8  Système"
if [ -r /etc/os-release ]; then . /etc/os-release; fi
if [ "${ID:-}" = "ubuntu" ]; then ok "Ubuntu ${VERSION_ID:-?}"; else warn "Distribution ${PRETTY_NAME:-inconnue} (testé sur Ubuntu 24.04)"; fi
[ "$(uname -m)" = "x86_64" ] && ok "architecture x86_64" || warn "architecture $(uname -m) non testée"

bold "2/8  Python"
PY="$(command -v python3 || true)"
[ -n "$PY" ] || { err "python3 introuvable (sudo apt install python3)"; exit 1; }
PYV="$($PY -c 'import sys;print("%d.%d"%sys.version_info[:2])')"
$PY -c 'import sys; sys.exit(0 if sys.version_info>=(3,10) else 1)' || { err "Python $PYV < 3.10"; exit 1; }
ok "Python $PYV"
$PY -c 'import venv, ensurepip' 2>/dev/null && ok "module venv" || { err "module venv absent"; MISSING_APT="python3-venv"; }

bold "3/8  Audio (PipeWire / PulseAudio)"
MISSING_APT="${MISSING_APT:-}"
command -v pactl >/dev/null && ok "pactl $(pactl --version | head -1 | awk '{print $2}')" || { err "pactl absent"; MISSING_APT="$MISSING_APT pulseaudio-utils"; }
ldconfig -p | grep -q libpulse-simple.so.0 && ok "libpulse-simple" || { err "libpulse-simple absente"; MISSING_APT="$MISSING_APT libpulse0"; }
if pactl info >/dev/null 2>&1; then
  ok "serveur : $(LC_ALL=C.UTF-8 pactl info | sed -n 's/^Server Name: //p')"
else
  err "serveur audio injoignable (systemctl --user status pipewire pipewire-pulse)"
fi
for u in pipewire pipewire-pulse wireplumber; do
  s="$(systemctl --user is-active "$u" 2>/dev/null || true)"; [ "$s" = active ] && ok "$u actif" || warn "$u : ${s:-inconnu}"
done
id -nG | tr ' ' '\n' | grep -qx audio && ok "membre du groupe audio" || ok "accès audio via la session utilisateur (groupe audio non requis avec PipeWire)"
ldconfig -p | grep -q libxcb-cursor.so.0 || { warn "libxcb-cursor0 absente : nécessaire seulement pour Qt sous X11 (Wayland fonctionne sans)"; OPT_APT="libxcb-cursor0"; }

if [ -n "${MISSING_APT// /}" ] || [ -n "${OPT_APT:-}" ]; then
  echo "  Paquets système conseillés : ${MISSING_APT} ${OPT_APT:-}"
  if [ -n "${MISSING_APT// /}" ] && [ "$YES" = 0 ] && ask "Les installer maintenant avec sudo apt ?"; then
    sudo apt-get install -y $MISSING_APT ${OPT_APT:-}
  elif [ -n "${MISSING_APT// /}" ]; then
    err "Installez-les puis relancez : sudo apt install ${MISSING_APT}"; exit 1
  fi
fi

bold "4/8  Matériel"
CPU="$(LC_ALL=C lscpu | sed -n 's/^Model name: *//p')"
ok "CPU : $CPU ($(nproc) threads, $(grep -o -w -E 'avx2|avx512f' /proc/cpuinfo | sort -u | tr '\n' ' '))"
TORCH_INDEX="https://download.pytorch.org/whl/cpu"
if command -v nvidia-smi >/dev/null && nvidia-smi >/dev/null 2>&1; then
  ok "GPU NVIDIA : $(nvidia-smi --query-gpu=name,driver_version --format=csv,noheader | head -1)"
  TORCH_INDEX="https://download.pytorch.org/whl/cu124"
  warn "PyTorch CUDA sera installé (le pilote NVIDIA existant est utilisé, rien n'est modifié)"
else
  ok "pas de GPU NVIDIA utilisable : PyTorch CPU (aucun pilote ne sera installé)"
fi
echo "  RAM : $(free -h | awk '/^Mem/ {print $2" total, "$7" disponible"}')"

bold "5/8  Environnement Python (.venv)"
[ -d "$VENV" ] || $PY -m venv "$VENV"
"$VENV/bin/python" -m pip install -q --upgrade pip wheel setuptools
if ! "$VENV/bin/python" -c "import torch" 2>/dev/null; then
  echo "  Installation de PyTorch ($TORCH_INDEX)…"
  retry "$VENV/bin/pip" install --retries 20 --timeout 60 torch --index-url "$TORCH_INDEX"
fi
CONSTRAINT=""; [ -f requirements-lock.txt ] && CONSTRAINT="-c requirements-lock.txt"
retry "$VENV/bin/pip" install --retries 20 --timeout 60 $CONSTRAINT numpy scipy pyyaml psutil PySide6-Essentials audioseal omegaconf einops pytest pytest-qt pytest-timeout
"$VENV/bin/pip" install -q --retries 10 $CONSTRAINT onnxruntime || warn "onnxruntime non installé (optionnel)"
"$VENV/bin/pip" install -q --no-deps -e .
ok "VoxShift $("$VENV/bin/python" -c 'import voxshift;print(voxshift.__version__)') installé dans .venv"

bold "6/8  Modèles IA et extraits de démonstration"
mkdir -p assets/samples
SB=https://download.pytorch.org/torchaudio/tutorial-assets
[ -f assets/samples/demo_librispeech_1688.wav ] || curl -sfL --retry 5 -o assets/samples/demo_librispeech_1688.wav "$SB/ctc-decoding/1688-142285-0007.wav" || warn "extrait LibriSpeech non téléchargé"
[ -f assets/samples/demo_voices_sp0307.wav ] || curl -sfL --retry 5 -o assets/samples/demo_voices_sp0307.wav "$SB/Lab41-SRI-VOiCES-src-sp0307-ch127535-sg0042.wav" || warn "extrait VOiCES non téléchargé"
if [ "$MODELS" = 1 ]; then
  "$VENV/bin/voxshift-cli" models list
  if ask "Télécharger les modèles requis (~445 Mo, licence MIT, depuis Hugging Face) ?"; then
    retry "$VENV/bin/voxshift-cli" models download
  else
    warn "modèles non téléchargés : seules les voix DSP fonctionneront (voxshift-cli models download)"
  fi
fi

bold "7/8  Micro virtuel"
if [ "$VMIC_TEST" = 1 ] && ask "Créer un micro virtuel temporaire pour vérifier qu'il transmet le son, puis le supprimer ?"; then
  "$VENV/bin/voxshift-cli" vmic create >/dev/null && "$VENV/bin/voxshift-cli" vmic verify && ok "micro virtuel fonctionnel" || err "test du micro virtuel en échec (voir ./scripts/diagnostics.sh)"
  "$VENV/bin/voxshift-cli" vmic remove >/dev/null || true
else
  echo "  (le micro virtuel sera créé au premier démarrage du traitement)"
fi

if [ "$DESKTOP" = 1 ] && ask "Ajouter VoxShift au menu des applications ?"; then
  mkdir -p "$HOME/.local/share/applications"
  cat > "$HOME/.local/share/applications/voxshift.desktop" <<EOF
[Desktop Entry]
Type=Application
Name=VoxShift
Comment=Transformation vocale en temps réel (micro virtuel)
Exec=$ROOT/scripts/start.sh
Icon=$ROOT/assets/voxshift.svg
Terminal=false
Categories=AudioVideo;Audio;
Actions=call;bypass;

[Desktop Action call]
Name=Mode appel (marche/arrêt)
Exec=$VENV/bin/voxshift-cli control call

[Desktop Action bypass]
Name=Voix originale / transformée
Exec=$VENV/bin/voxshift-cli control bypass
EOF
  ok "raccourci créé"
fi

bold "8/8  Vérifications finales"
"$VENV/bin/voxshift-cli" diagnostics || true
echo
bold "Installation terminée."
echo "  Lancer l'interface :      ./scripts/start.sh"
echo "  Sans interface :          ./scripts/start.sh --headless --voice naturel-feminin"
echo "  Arrêter :                 ./scripts/stop.sh"
echo "  Diagnostic :              ./scripts/diagnostics.sh"
