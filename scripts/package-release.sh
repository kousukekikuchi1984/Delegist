#!/bin/sh
set -eu

if [ "$#" -ne 4 ]; then
    printf 'Usage: sh scripts/package-release.sh VERSION RUST_TARGET BINARY OUTPUT_DIRECTORY\n' >&2
    exit 1
fi
version=$1
case "$version" in *[!0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz.-]*) printf 'Invalid release version\n' >&2; exit 1 ;; esac
number='(0|[1-9][0-9]*)'
identifier='(0|[1-9][0-9]*|[0-9]*[A-Za-z-][0-9A-Za-z-]*)'
printf '%s\n' "$version" | LC_ALL=C grep -Eq "^v$number\.$number\.$number(-$identifier(\.$identifier)*)?$" ||
    { printf 'Invalid release version\n' >&2; exit 1; }
case "$2" in
    x86_64-unknown-linux-musl) platform=linux-x86_64 ;;
    aarch64-unknown-linux-musl) platform=linux-aarch64 ;;
    x86_64-apple-darwin) platform=macos-x86_64 ;;
    aarch64-apple-darwin) platform=macos-aarch64 ;;
    *) printf 'Unsupported release target: %s\n' "$2" >&2; exit 1 ;;
esac
asset=$4/delegist-$version-$platform
mkdir -p "$4"
cp "$3" "$asset"
chmod 755 "$asset"
if command -v sha256sum >/dev/null 2>&1; then
    checksum=$(sha256sum < "$asset")
else
    checksum=$(shasum -a 256 < "$asset")
fi
printf '%s\n' "${checksum%% *}" > "$asset.sha256"
