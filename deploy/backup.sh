#!/bin/sh
# Read only finalized, content-addressed media. Use a separate volume for disaster recovery.
set -eu
umask 077
: "${STUDIO_DATA:?set STUDIO_DATA}"
: "${STUDIO_BACKUP:?set STUDIO_BACKUP}"
mkdir -p "$STUDIO_BACKUP/files"
stamp=$(date -u +%Y%m%dT%H%M%SZ)
dump=$STUDIO_BACKUP/$stamp.dump
docker compose -f deploy/compose.yaml exec -T db pg_dump -Fc -U studio studio > "$dump.tmp"
docker compose -f deploy/compose.yaml exec -T db pg_restore --list < "$dump.tmp" >/dev/null
for file in "$STUDIO_DATA"/files/*.flac "$STUDIO_DATA"/files/*.video; do
    test -f "$file" || continue
    name=$(basename "$file")
    target=$STUDIO_BACKUP/files/$name
    test ! -e "$target" || continue
    cp --reflink=auto "$file" "$target.tmp"
    test "$(sha256sum "$target.tmp" | cut -d ' ' -f 1)" = "${name%.*}"
    mv "$target.tmp" "$target"
done
mv "$dump.tmp" "$dump"
echo "$stamp"
