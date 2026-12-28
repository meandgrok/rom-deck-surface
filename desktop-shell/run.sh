#!/usr/bin/env bash
# Rosewood OS desktop shell (Linux / macOS).
# Starts the Electron desktop app, which opens Rosewood OS with native roseWEB and grokCHAT windows.
#
#   ./run.sh                          start the sibling ../rom-surface server on a free port and open it
#   ROSEWOOD_FULLSCREEN=1 ./run.sh    start in fullscreen (F11 toggles fullscreen any time)
#   ROSEWOOD_URL=http://127.0.0.1:8787 ./run.sh   open a Rosewood that is already running
#   ./run.sh --rosewood-dir /path/to/rom-surface [--port 43177]
set -euo pipefail
cd "$(dirname "$0")"

if ! command -v node >/dev/null 2>&1 || ! command -v npm >/dev/null 2>&1; then
  echo "Node.js and npm are required. Install them from https://nodejs.org and run this again." >&2
  exit 1
fi
if ! command -v python3 >/dev/null 2>&1 && [ -z "${ROSEWOOD_URL:-}" ]; then
  echo "python3 is required to start the Rosewood server (or set ROSEWOOD_URL to a running Rosewood)." >&2
  exit 1
fi
if [ ! -x node_modules/.bin/electron ]; then
  echo "Installing the desktop shell dependencies (first run only)..."
  npm install --no-audit --no-fund
fi

exec node_modules/.bin/electron . "$@"
