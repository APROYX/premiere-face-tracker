#!/usr/bin/env bash
# Developer / source installer for macOS (requires Python 3.10+ with mediapipe, opencv-python, numpy)
set -euo pipefail

SRC="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
DEST="$HOME/Library/Application Support/Adobe/CEP/extensions/FaceTracker"

rm -rf "$DEST"
mkdir -p "$DEST"

cp -R "$SRC/CSXS" "$DEST/"
cp -R "$SRC/jsx" "$DEST/"
cp -R "$SRC/js" "$DEST/"
cp -R "$SRC/css" "$DEST/"
cp -R "$SRC/tracker" "$DEST/"
cp "$SRC/index.html" "$DEST/"

for ver in 9 10 11 12; do
  defaults write "com.adobe.CSXS.$ver" PlayerDebugMode 1
done

echo "Installed Face Tracker CEP plugin to: $DEST"
echo "Restart Adobe Premiere Pro, then open: Window -> Extensions -> Face Tracker"
