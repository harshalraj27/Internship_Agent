#!/usr/bin/env bash
# Kept for the old usage; the work is done by shots.mjs (true 390 px layouts via device
# emulation; plain `msedge --window-size=390` lays pages out at 518 px and crops them).
# usage: bash scripts/shots.sh <out-dir> [base-url] [pages...]
set -euo pipefail
OUT=$(cygpath -am "$1"); shift   # a Windows path for Node; page paths like /pipeline stay as typed
cd "$(dirname "$0")/.."
MSYS_NO_PATHCONV=1 exec node scripts/shots.mjs "$OUT" "$@"
