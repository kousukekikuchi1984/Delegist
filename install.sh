#!/bin/sh
# Install a specific Delegist release without a Rust toolchain.
set -eu

fail() { printf '%s\n' "$*" >&2; exit 1; }
[ "$#" -eq 1 ] || fail "Usage: sh install.sh vMAJOR.MINOR.PATCH[-PRERELEASE]"
version=$1
case "$version" in *[!0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz.-]*) printf 'Invalid release version\n' >&2; exit 1 ;; esac
number='(0|[1-9][0-9]*)'
identifier='(0|[1-9][0-9]*|[0-9]*[A-Za-z-][0-9A-Za-z-]*)'
printf '%s\n' "$version" | LC_ALL=C grep -Eq "^v$number\.$number\.$number(-$identifier(\.$identifier)*)?$" ||
    fail "Expected a release version such as v0.1.0-alpha.2"

case $(uname -s) in
    Linux) os=linux ;;
    Darwin) os=macos ;;
    *) fail "Unsupported operating system" ;;
esac
case $(uname -m) in
    x86_64|amd64) arch=x86_64 ;;
    arm64|aarch64) arch=aarch64 ;;
    *) fail "Unsupported CPU architecture" ;;
esac

asset=delegist-$version-$os-$arch
destination=${DELEGIST_INSTALL_DIR:-"${HOME:?HOME is required}/.local/bin"}
case "$destination" in /*) ;; *) fail "DELEGIST_INSTALL_DIR must be an absolute path" ;; esac
mkdir -p "$destination"
[ ! -d "$destination/delegist" ] ||
    fail "Installation path is a directory: $destination/delegist"
stage=$(mktemp -d "$destination/.delegist-install.XXXXXXXX")
trap 'rm -rf "$stage"' 0
trap 'exit 1' HUP INT TERM

for name in "$asset" "$asset.sha256"; do
    if [ -n "${DELEGIST_RELEASE_DIR:-}" ]; then
        cp "$DELEGIST_RELEASE_DIR/$name" "$stage/$name"
    else
        curl --fail --silent --show-error --location --proto '=https' --proto-redir '=https' \
            "https://github.com/kousukekikuchi1984/Delegist/releases/download/$version/$name" \
            --output "$stage/$name"
    fi
done

expected=$(cat "$stage/$asset.sha256")
[ "${#expected}" -eq 64 ] || fail "Invalid SHA-256 checksum file"
case "$expected" in *[!0-9a-f]*) fail "Invalid SHA-256 checksum file" ;; esac
if command -v sha256sum >/dev/null 2>&1; then
    actual=$(sha256sum < "$stage/$asset")
elif command -v shasum >/dev/null 2>&1; then
    actual=$(shasum -a 256 < "$stage/$asset")
else
    fail "Install sha256sum or shasum to verify the release artifact"
fi
[ "${actual%% *}" = "$expected" ] || fail "SHA-256 checksum mismatch"

chmod 755 "$stage/$asset"
mv -f "$stage/$asset" "$destination/delegist"
printf 'Installed delegist %s in %s\n' "$version" "$destination"
