#!/bin/sh
# Explicit setup step. The dispatcher does not call this script.
set -eu

[ "$#" -eq 1 ] || { printf 'Usage: sh scripts/provision-runtime.sh ABSOLUTE_PREFIX\n' >&2; exit 1; }
prefix=$1
case "$prefix" in /*) ;; *) printf 'Use an absolute installation prefix\n' >&2; exit 1 ;; esac
[ "$(node --version)" = v24.16.0 ] || { printf 'Expected Node.js 24.16.0 on PATH\n' >&2; exit 1; }
case "$(uname -s):$(uname -m)" in
    Linux:x86_64|Linux:amd64) native=opencode-linux-x64-baseline ;;
    Linux:aarch64|Linux:arm64) native=opencode-linux-arm64 ;;
    Darwin:x86_64|Darwin:amd64) native=opencode-darwin-x64-baseline ;;
    Darwin:aarch64|Darwin:arm64) native=opencode-darwin-arm64 ;;
    *) printf 'Unsupported runtime platform\n' >&2; exit 1 ;;
esac

npm install --prefix "$prefix" --save-exact --ignore-scripts --no-audit --no-fund \
    acpx@0.23.0 @agentclientprotocol/codex-acp@1.1.5 @openai/codex@0.144.6 \
    @agentclientprotocol/claude-agent-acp@0.95.0 "$native@1.19.6"
[ -x "$prefix/node_modules/$native/bin/opencode" ]
ln -sfn "../$native/bin/opencode" "$prefix/node_modules/.bin/opencode"
printf 'Add %s/node_modules/.bin to the trusted PATH.\n' "$prefix"
