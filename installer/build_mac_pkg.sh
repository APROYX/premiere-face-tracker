#!/usr/bin/env bash
# Builds standalone macOS face_tracker binary (PyInstaller --onedir) and packages
# the Adobe Premiere Pro CEP plugin into a double-click macOS .pkg installer.
set -euo pipefail

PKG_NAME="${1:-FaceTracker-macOS.pkg}"
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
ROOT="$(cd "$SCRIPT_DIR/.." && pwd)"
BUILD_DIR="$ROOT/build_tmp_mac"
DIST_DIR="$ROOT/dist"
PKG_ROOT="$BUILD_DIR/pkgroot"
PKG_SCRIPTS="$BUILD_DIR/scripts"
EXT_DEST="$PKG_ROOT/Library/Application Support/Adobe/CEP/extensions/FaceTracker"

rm -rf "$BUILD_DIR"
mkdir -p "$EXT_DEST/tracker" "$PKG_SCRIPTS" "$DIST_DIR"

echo "[1/3] Building standalone macOS face_tracker binary with PyInstaller..."
cd "$ROOT"
pyinstaller --noconfirm --clean --onedir --console \
  --name face_tracker \
  --distpath "$BUILD_DIR/py_dist" \
  --workpath "$BUILD_DIR/py_work" \
  --specpath "$BUILD_DIR" \
  --collect-all mediapipe \
  --exclude-module tensorflow \
  --exclude-module tensorboard \
  --exclude-module keras \
  --exclude-module onnxruntime \
  --exclude-module scipy \
  --exclude-module pandas \
  --exclude-module torch \
  --exclude-module tkinter \
  --exclude-module IPython \
  --exclude-module jupyter \
  --add-data "$ROOT/tracker/models/face_landmarker.task:models" \
  "$ROOT/tracker/face_tracker.py"

echo "[2/3] Staging CEP plugin + standalone binary..."
cp -R "$ROOT/CSXS" "$EXT_DEST/"
cp -R "$ROOT/jsx" "$EXT_DEST/"
cp -R "$ROOT/js" "$EXT_DEST/"
cp -R "$ROOT/css" "$EXT_DEST/"
cp "$ROOT/index.html" "$EXT_DEST/"
cp -R "$BUILD_DIR/py_dist/face_tracker" "$EXT_DEST/tracker/face_tracker"
chmod +x "$EXT_DEST/tracker/face_tracker/face_tracker"

cat > "$PKG_SCRIPTS/postinstall" << 'EOF'
#!/usr/bin/env bash
set -e
EXT_DIR="/Library/Application Support/Adobe/CEP/extensions/FaceTracker"
chmod +x "$EXT_DIR/tracker/face_tracker/face_tracker" 2>/dev/null || true
xattr -dr com.apple.quarantine "$EXT_DIR" 2>/dev/null || true

CONSOLE_USER="$(stat -f%Su /dev/console 2>/dev/null || true)"
if [ -n "$CONSOLE_USER" ] && [ "$CONSOLE_USER" != "root" ]; then
  for ver in 9 10 11 12; do
    sudo -u "$CONSOLE_USER" defaults write "com.adobe.CSXS.$ver" PlayerDebugMode 1 2>/dev/null || true
  done
fi
exit 0
EOF
chmod +x "$PKG_SCRIPTS/postinstall"

echo "[3/3] Building macOS installer package: $DIST_DIR/$PKG_NAME ..."
pkgbuild \
  --root "$PKG_ROOT" \
  --scripts "$PKG_SCRIPTS" \
  --identifier "com.arya.premiere.facetracker" \
  --version "2.0.1" \
  --install-location "/" \
  "$DIST_DIR/$PKG_NAME"

ls -lh "$DIST_DIR/$PKG_NAME"
