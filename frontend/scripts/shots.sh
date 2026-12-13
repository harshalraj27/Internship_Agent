#!/usr/bin/env bash
# Screenshots of dashboard pages with headless Edge (no extra dependency).
# usage: bash scripts/shots.sh <out-dir> [base-url] [pages...]
# Writes <page>-<theme>-<width>.png for light/dark at 1440 and 390 px.
set -euo pipefail
OUT="$1"; BASE="${2:-http://localhost:3000}"; shift 2 || true
PAGES=("$@"); [ ${#PAGES[@]} -eq 0 ] && PAGES=("/" "/pipeline")
EDGE="/c/Program Files (x86)/Microsoft/Edge/Application/msedge.exe"
mkdir -p "$OUT"
OUTW=$(cygpath -aw "$OUT")
for p in "${PAGES[@]}"; do
  name=$(echo "$p" | sed 's#^/$#today#; s#^/##; s#/#-#g')
  for theme in light dark; do
    for w in 1440 390; do
      h=$([ "$w" = 1440 ] && echo 2200 || echo 2600)
      prof=$(mktemp -d)
      flags=(--headless=new --disable-gpu --hide-scrollbars --no-first-run
             --user-data-dir="$(cygpath -w "$prof")" --virtual-time-budget=8000
             --window-size="$w,$h" --screenshot="$OUTW\\$name-$theme-$w.png")
      [ "$theme" = dark ] && flags+=(--blink-settings=preferredColorScheme=0)
      [ "$theme" = light ] && flags+=(--blink-settings=preferredColorScheme=1)
      "$EDGE" "${flags[@]}" "$BASE$p?theme=$theme" >/dev/null 2>&1 || true
      rm -rf "$prof"
      echo "$name-$theme-$w.png"
    done
  done
done
