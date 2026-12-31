#!/bin/bash
# Downloads every commercial in downloads.tsv into the folder given as $1 (already-downloaded files are skipped).
# Run on the home server:  bash fetch-commercials.sh /srv/quondextv/commercials
set -u
DEST="${1:?destination folder}"
LIST="$DEST/downloads.tsv"
mkdir -p "$DEST/80s" "$DEST/90s" "$DEST/00s"
fetch() {
  url="$1"; path="$2"
  [ -s "$DEST/$path" ] && return 0
  curl -fsSL --retry 4 --retry-delay 5 -o "$DEST/$path.part" "$url" && mv "$DEST/$path.part" "$DEST/$path" || { rm -f "$DEST/$path.part"; echo "FAILED $path"; }
}
export -f fetch; export DEST
tr '\t' '\n' < "$LIST" | xargs -d '\n' -n 2 -P 3 bash -c 'fetch "$0" "$1"'
echo "DONE $(find "$DEST/80s" "$DEST/90s" "$DEST/00s" -name '*.mp4' | wc -l) files"
