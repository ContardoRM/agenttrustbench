#!/bin/bash
# Renders docs/publication/figures/*.mmd to SVG and PNG with a pinned, locally installed Mermaid CLI.
# Reproduce: Node >= 20, a local Chrome or Chromium (CHROME_PATH), then
#   mkdir -p build/tools/mermaid && cd build/tools/mermaid && echo '{"private":true}' > package.json \
#     && PUPPETEER_SKIP_DOWNLOAD=1 npm install --save-exact @mermaid-js/mermaid-cli@11.17.1
# No network access at render time; no browser download.
set -euo pipefail
ROOT=$(cd "$(dirname "$0")/../../.." && pwd); T="$ROOT/build/tools/mermaid"; F="$ROOT/docs/publication/figures"
MMDC="$T/node_modules/.bin/mmdc"; [ "$("$MMDC" --version)" = 11.17.1 ] || { echo "mermaid-cli 11.17.1 required" >&2; exit 1; }
CHROME_PATH="${CHROME_PATH:-/Applications/Google Chrome.app/Contents/MacOS/Google Chrome}"
P=$(mktemp); trap 'rm -f "$P"' EXIT
printf '{"executablePath": "%s", "args": ["--no-sandbox", "--disable-gpu"]}\n' "$CHROME_PATH" > "$P"
for f in fig-architecture fig-methodology fig-agent-flow; do
  "$MMDC" -q -p "$P" -c "$F/mermaid/mermaid-config.json" -b white -w "${WIDTH:-1400}" -i "$F/$f.mmd" -o "$F/$f.svg"
  "$MMDC" -q -p "$P" -c "$F/mermaid/mermaid-config.json" -b white -w "${WIDTH:-1400}" -s 2 -i "$F/$f.mmd" -o "$F/$f.png"
  echo "rendered $f"
done
