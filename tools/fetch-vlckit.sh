#!/bin/bash
# Downloads VideoLAN's official player library for Apple TV (TVVLCKit 3.7.4) into Vendor/.
# The address and checksum come from VideoLAN's own published package description.
set -euo pipefail
cd "$(dirname "$0")/.."
URL="https://download.videolan.org/cocoapods/prod/TVVLCKit-3.0-20260930-0854.tar.xz"
SHA="07892cae8e59e95a23f1fcf11692f802eae106312aa5ad9782faa2556b2d65d5"
if [ -d Vendor/TVVLCKit.xcframework ]; then echo "VLC library already present."; exit 0; fi
mkdir -p Vendor/download
curl -fL --progress-bar -o Vendor/download/tvvlckit.tar.xz "$URL"
echo "$SHA  Vendor/download/tvvlckit.tar.xz" | shasum -a 256 -c -
tar -xf Vendor/download/tvvlckit.tar.xz -C Vendor/download
FOUND=$(find Vendor/download -name "TVVLCKit.xcframework" -maxdepth 4 | head -1)
[ -n "$FOUND" ] || { echo "TVVLCKit.xcframework not found in the download"; exit 1; }
mv "$FOUND" Vendor/TVVLCKit.xcframework
rm -rf Vendor/download
echo "VLC library ready."
