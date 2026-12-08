#!/usr/bin/env bash
set -euo pipefail
root=$(cd "$(dirname "$0")/.." && pwd)
top=${1:-openwrt}
read -r label url sha < "$root/configs/sources.lock"
[[ $label == source && $sha =~ ^[0-9a-f]{40}$ && ! -e $top ]]
git init -q "$top"
git -C "$top" fetch --depth=1 "$url" "$sha"
git -C "$top" -c advice.detachedHead=false checkout -q --detach FETCH_HEAD
[[ $(git -C "$top" rev-parse HEAD) == "$sha" ]]
# Pre-fetch each pinned feed once. OpenWrt indexes these local checkouts using src-link.
mkdir -p "$top/feed-sources"
: > "$top/feeds.conf"
while read -r label url sha; do
  [[ $label =~ ^[a-z]+$ && $sha =~ ^[0-9a-f]{40}$ && $url == https://github.com/* ]]
  dest="$top/feed-sources/$label"
  git init -q "$dest"
  git -C "$dest" fetch --depth=1 "$url" "$sha"
  git -C "$dest" -c advice.detachedHead=false checkout -q --detach FETCH_HEAD
  [[ $(git -C "$dest" rev-parse HEAD) == "$sha" ]]
  printf 'src-link %s %s\n' "$label" "$(realpath "$dest")" >> "$top/feeds.conf"
done < <(tail -n +2 "$root/configs/sources.lock")
# Feed checkouts live outside package/ so only recipes selected by feeds enter Kconfig.
(cd "$top"; ./scripts/feeds update -a; ./scripts/feeds install -a -p luci; ./scripts/feeds install honk luci-app-honk; ./scripts/feeds install -a)
bash "$root/scripts/apply-nx30pro-112m.sh" "$top"
bash "$root/scripts/configure.sh" "$top"
