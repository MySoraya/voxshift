#!/usr/bin/env bash
# Construit dist/VoxShift-<version>-installer.run : un seul fichier, auto-extractible, sans sudo.
# Contenu : le code versionné (git archive). PyTorch et les modèles IA sont téléchargés à l'installation.
set -euo pipefail
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"; cd "$ROOT"
VER="$(python3 -c 'import re;print(re.search(r"__version__ = \"(.+?)\"", open("src/voxshift/__init__.py").read()).group(1))')"
OUT="dist/VoxShift-$VER-installer.run"; mkdir -p dist
[ -z "$(git status --porcelain)" ] || echo "⚠ modifications non commitées : seules les versions commitées sont incluses"
TMP="$(mktemp -d)"; trap 'rm -rf "$TMP"' EXIT
git archive --format=tar.gz --prefix=voxshift/ HEAD > "$TMP/payload.tar.gz"
cat > "$OUT" <<HEADER
#!/usr/bin/env bash
# VoxShift $VER — installateur (Ubuntu 22.04+/PipeWire, sans droits administrateur)
#   chmod +x VoxShift-$VER-installer.run && ./VoxShift-$VER-installer.run [--dir DOSSIER] [options de install.sh]
set -euo pipefail
DEST="\$HOME/VoxShift"
ARGS=()
while [ \$# -gt 0 ]; do case "\$1" in --dir) DEST="\$2"; shift 2;; --extract-only) EXTRACT_ONLY=1; shift;; *) ARGS+=("\$1"); shift;; esac; done
echo "VoxShift $VER — installation dans \$DEST"
if [ -e "\$DEST/src/voxshift" ]; then echo "Mise à jour d'une installation existante (vos modèles, voix et réglages sont conservés)."; fi
mkdir -p "\$DEST"
LINE=\$(awk '/^__PAYLOAD__\$/{print NR + 1; exit 0}' "\$0")
tail -n +"\$LINE" "\$0" | tar -xz -C "\$DEST" --strip-components=1
chmod +x "\$DEST"/scripts/*.sh "\$DEST"/packaging/*.sh 2>/dev/null || true
[ -n "\${EXTRACT_ONLY:-}" ] && { echo "Fichiers extraits dans \$DEST"; exit 0; }
exec "\$DEST/scripts/install.sh" "\${ARGS[@]}"
__PAYLOAD__
HEADER
cat "$TMP/payload.tar.gz" >> "$OUT"
chmod +x "$OUT"
sha256sum "$OUT" | tee "$OUT.sha256"
# Archive Windows (même code ; installation par scripts\install.ps1)
ZIP="dist/VoxShift-$VER-windows.zip"
git archive --format=zip --prefix=VoxShift/ HEAD > "$ZIP"
sha256sum "$ZIP" | tee "$ZIP.sha256"
ls -la "$OUT"
