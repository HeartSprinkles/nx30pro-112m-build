#!/usr/bin/env bash
set -euo pipefail

ROOT=$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)
FEED="$ROOT/openwrt/feed-sources/honk"
CORE_PATCH="$ROOT/patches/honk-core-low-memory.patch"
BUILDER_PATCH="$ROOT/patches/kenzok8-build-core-low-memory.patch"
INIT_PATCH="$ROOT/patches/honk-feed-init.patch"

for path in "$FEED/ci/build-core.sh" "$FEED/honk/Makefile" "$CORE_PATCH" "$BUILDER_PATCH" "$INIT_PATCH"; do
  test -e "$path" || { echo "missing required path: $path" >&2; exit 1; }
done

git -C "$FEED" apply --check "$BUILDER_PATCH"
git -C "$FEED" apply "$BUILDER_PATCH"
git -C "$FEED" apply --check "$INIT_PATCH"
git -C "$FEED" apply "$INIT_PATCH"

git -C "$FEED" diff --check

CORE_ARCHS=aarch64 \
HONK_EXTRA_CORE_PATCH="$CORE_PATCH" \
  "$FEED/ci/build-core.sh"

ARCHIVE=$(find "$FEED/artifacts/cache" -maxdepth 1 -type f \
  -name 'honk-core-*-aarch64.tar.gz' -print -quit)
test -n "$ARCHIVE"

# Record the additional source patch in the feed provenance alongside the
# upstream config-validate patch recorded by kenzok8's builder.
python3 - "$FEED/honk/generated-provenance.json" "$CORE_PATCH" <<'PYPROV'
import hashlib
import json
import sys
from pathlib import Path

provenance, patch = map(Path, sys.argv[1:])
data = json.loads(provenance.read_text())
data["core"]["low_memory_patch_sha256"] = hashlib.sha256(patch.read_bytes()).hexdigest()
provenance.write_text(json.dumps(data, indent=2) + "\n")
PYPROV

# Force the package recipe to consume the freshly built local archive.
printf '\nPKG_SOURCE_URL:=file://%s/\n' "$FEED/artifacts/cache" \
  >> "$FEED/honk/generated-stage.mk"

cp "$ARCHIVE" "$ROOT/verified-config/"
cp "$FEED/honk/generated-stage.mk" "$ROOT/verified-config/honk-core-generated-stage.mk"
cp "$FEED/honk/generated-provenance.json" "$ROOT/verified-config/honk-core-generated-provenance.json"
printf '%s\n' "$ARCHIVE" > "$ROOT/verified-config/honk-core-archive-path.txt"
sha256sum "$ARCHIVE" > "$ROOT/verified-config/honk-core-SHA256SUMS"
file "$ARCHIVE"
cat "$ROOT/verified-config/honk-core-SHA256SUMS"
