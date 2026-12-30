#!/bin/sh
# Builds packaging/build/threadline.icns from the PNG icons (macOS only: uses sips and iconutil).
# Run from the repository root before PyInstaller.
set -e
SRC=assets/brand/png/icon-1024.png
SET=packaging/build/threadline.iconset
mkdir -p "$SET"
for size in 16 32 128 256 512; do
  sips -z $size $size "$SRC" --out "$SET/icon_${size}x${size}.png" >/dev/null
  double=$((size * 2))
  sips -z $double $double "$SRC" --out "$SET/icon_${size}x${size}@2x.png" >/dev/null
done
iconutil -c icns "$SET" -o packaging/build/threadline.icns
echo "packaging/build/threadline.icns"
