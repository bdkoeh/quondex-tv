#!/bin/bash
# Double-click this file in Finder on the Mac mini to build QUONDEX TV and install it on every Apple TV that is paired with this Mac and switched on.
# It has to run from the Mac's own screen: signing needs the login keychain,
# which remote (SSH) sessions cannot use.
cd "$(dirname "$0")" || exit 1
export PATH=/opt/homebrew/bin:$PATH
mkdir -p build
LOG="$PWD/build/install.log"
RESULT="$PWD/build/install-result.txt"
DD="$PWD/build/dd-signed"
rm -f "$RESULT"
finish() { echo "$1" > "$RESULT"; echo; echo "$1"; [ -t 0 ] && [ -z "$QTV_NO_WAIT" ] && read -r -p "Press Return to close."; exit "$2"; }

# Every Apple TV paired with this Mac that is on right now: "identifier<TAB>name" per line.
TVS=$(xcrun devicectl list devices 2>/dev/null | awk '/AppleTV/ && /(available|connected)/ && !/unavailable/ {
  for (i = 2; i <= NF; i++) if ($i == "(UDID)") { name = $1; for (j = 2; j < i - 1; j++) name = name " " $j; print $(i-1) "\t" name } }')
[ -n "$TVS" ] || finish "FAILED: no reachable Apple TV. Turn the Apple TV on (same network as this Mac) and run this again." 1

echo "Building QUONDEX TV (the first time takes a few minutes)..."
echo "If macOS asks whether codesign may use your signing key, choose Always Allow."
bash tools/fetch-vlckit.sh > "$LOG" 2>&1 || finish "FAILED: could not download the VLC player library. Details: $LOG" 1
xcodegen generate >> "$LOG" 2>&1
DONE=""; MISSED=""
while IFS=$'\t' read -r TV NAME; do
  echo "Building for $NAME..."
  if ! xcodebuild -project QuondexTV.xcodeproj -scheme QuondexTV -configuration Release -destination "id=$TV" \
        -derivedDataPath "$DD" -allowProvisioningUpdates -allowProvisioningDeviceRegistration build >> "$LOG" 2>&1 < /dev/null; then
    grep -E "error|errSec|BUILD" "$LOG" | tail -15
    MISSED="$MISSED $NAME (build failed);"; continue
  fi
  echo "Installing on $NAME..."
  if xcrun devicectl device install app --device "$TV" "$DD/Build/Products/Release-appletvos/QuondexTV.app" >> "$LOG" 2>&1 < /dev/null; then
    DONE="$DONE $NAME;"
  else
    tail -5 "$LOG"; MISSED="$MISSED $NAME (install failed);"
  fi
done <<< "$TVS"
if [ -n "$DONE" ] && [ -z "$MISSED" ]; then finish "INSTALLED: QUONDEX TV is on:$DONE" 0; fi
if [ -n "$DONE" ]; then finish "PARTLY INSTALLED: on:$DONE not on:$MISSED Details: $LOG" 1; fi
finish "FAILED:$MISSED Check the Apple TV is on and awake. Details: $LOG" 1
