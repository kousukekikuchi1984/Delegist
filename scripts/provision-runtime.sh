#!/bin/sh
# Explicit setup step. Delegist never downloads adapters during a turn.
set -eu
umask 077

[ "$#" -eq 1 ] || { printf 'Usage: sh scripts/provision-runtime.sh ABSOLUTE_NEW_PREFIX\n' >&2; exit 1; }
prefix=${1%/}
case "$prefix" in /*) ;; *) printf 'Use an absolute installation prefix\n' >&2; exit 1 ;; esac

codex_version=2.13.0
claude_version=0.116.0
opencode_version=1.19.6
case "$(uname -s):$(uname -m)" in
    Linux:x86_64|Linux:amd64)
        platform=linux-x64
        opencode_target=linux-x64-baseline
        ext=tar.gz
        codex_sha=489c70b64cc948285ab6b5d7bba441ff76246adf03af8dee4b63b025841aeb18
        claude_sha=bb1f5fa00225034003722e4fa007f08209e68db4b6fd33bff256574c6aab877f
        opencode_sha=8443113b3f3dfebf8b0fa91c4377e5519a62b9231732d9344a5df001e4a852b3
        ;;
    Linux:aarch64|Linux:arm64)
        platform=linux-arm64
        opencode_target=linux-arm64
        ext=tar.gz
        codex_sha=30633f258d19d57f3267bd3191392f994c0047b59ff2799f34bab5cf036d506b
        claude_sha=96af787d69cdd2aff3e88a22a5a5732059a1080c569d4460fe4d90690204866a
        opencode_sha=5b68c1f4c5e75b4134e664cc8f36d634d64208d4fcfe5bcf3b48bab699c2dbac
        ;;
    Darwin:x86_64|Darwin:amd64)
        platform=darwin-x64
        opencode_target=darwin-x64-baseline
        ext=zip
        codex_sha=91bde71e0015bbeb5fc04c53f4a6a13218086e343a74b07dc7c799abf6cb6e3e
        claude_sha=ea9f56b80afad7a0114ec309a3e55cae62e23e91a7fdd5c92a67c2db6d47b3d3
        opencode_sha=5f08d3f7d7555fdef8025f57aef89c5bc2448460827d4e225f815a308ce6976b
        ;;
    Darwin:aarch64|Darwin:arm64)
        platform=darwin-arm64
        opencode_target=darwin-arm64
        ext=zip
        codex_sha=62a6354463a2ca1cd9a3d0338c05553d387d342dd046b2bfdcca19b44e0c15d4
        claude_sha=bfd74068350a44a1e5a04efc5edeef7fa905351f66bc6f120626e5912c1010d7
        opencode_sha=c0be3f34dde2fdcb31b25120f303c6ed5b69b828f16e5e0fbecff21a882adda1
        ;;
    *) printf 'Unsupported runtime platform\n' >&2; exit 1 ;;
esac

if [ -e "$prefix" ] || [ -L "$prefix" ]; then
    printf 'The installation prefix already exists: %s\n' "$prefix" >&2
    exit 1
fi
mkdir -p "$(dirname "$prefix")"
stage=$(mktemp -d "$(dirname "$prefix")/.delegist-runtime.XXXXXXXX")
trap 'rm -rf "$stage"' EXIT
trap 'exit 1' HUP INT TERM

fetch() {
    repo=$1 version=$2 asset=$3 expected=$4 output=$5
    archive="$stage/$asset"
    curl --proto '=https' --proto-redir '=https' --fail --silent --show-error \
        --location --retry 3 --retry-all-errors --connect-timeout 15 \
        "https://github.com/$repo/releases/download/v$version/$asset" --output "$archive"
    if command -v sha256sum >/dev/null 2>&1; then
        digest=$(sha256sum < "$archive")
    else
        digest=$(shasum -a 256 < "$archive")
    fi
    if [ "${digest%% *}" != "$expected" ]; then
        printf 'SHA-256 mismatch for %s\n' "$asset" >&2
        exit 1
    fi
    mkdir "$output"
    case "$ext" in
        zip) unzip -q "$archive" -d "$output" ;;
        tar.gz) tar -xzf "$archive" -C "$output" ;;
    esac
    rm "$archive"
}

runtime="$stage/runtime"
mkdir -p "$runtime/bin"
codex_package="codex-acp-v$codex_version-$platform"
fetch Brevilabs/codex-acp-binary "$codex_version" "$codex_package.$ext" "$codex_sha" "$runtime/codex"
fetch agentclientprotocol/claude-agent-acp "$claude_version" "claude-agent-acp-$platform.$ext" "$claude_sha" "$runtime/claude"
fetch anomalyco/opencode "$opencode_version" "opencode-$opencode_target.$ext" "$opencode_sha" "$runtime/opencode"

for adapter in "codex/$codex_package/codex-acp" claude/claude-agent-acp opencode/opencode; do
    [ -x "$runtime/$adapter" ] || { printf 'Missing launcher: %s\n' "$adapter" >&2; exit 1; }
    ln -s "../$adapter" "$runtime/bin/${adapter##*/}"
done

# Exclusive destination creation avoids overwriting an existing runtime.
mkdir "$prefix"
if ! mv "$runtime" "$prefix/runtime"; then
    rmdir "$prefix"
    exit 1
fi
printf 'Add %s/runtime/bin to the trusted PATH.\n' "$prefix"
