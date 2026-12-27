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
if test -f "$STUDIO_DATA/profile.sqlite3"; then
    profile=$STUDIO_BACKUP/$stamp.profile.tar
    docker compose -f deploy/compose.yaml exec -T web /app/.venv/bin/python - > "$profile.tmp" <<'PY'
import sqlite3, sys, tarfile, tempfile
from pathlib import Path

with tempfile.TemporaryDirectory() as directory:
    target = Path(directory) / "profile.sqlite3"
    with sqlite3.connect("file:data/profile.sqlite3?mode=ro", uri=True) as source:
        with sqlite3.connect(target) as copy:
            source.backup(copy)
            assert copy.execute("PRAGMA quick_check").fetchone() == ("ok",)
    with tarfile.open(fileobj=sys.stdout.buffer, mode="w|") as tar:
        tar.add(target, arcname=target.name)
        for item in Path("data/calendar-plugins").glob("*"):
            if item.is_file() and not item.is_symlink() and item.suffix in (".stplug", ".json"):
                tar.add(item, arcname=item.relative_to("data"))
PY
    tar -tf "$profile.tmp" | grep -qx 'profile.sqlite3'
    mv "$profile.tmp" "$profile"
fi
mv "$dump.tmp" "$dump"
echo "$stamp"
