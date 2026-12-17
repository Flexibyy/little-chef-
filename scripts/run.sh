#!/usr/bin/env bash
# Startskript (Linux / macOS). Alle Argumente werden an main.py weitergereicht.
set -euo pipefail
cd "$(dirname "$0")/.."
if [ -f .venv/bin/activate ]; then
  # shellcheck disable=SC1091
  source .venv/bin/activate
fi
exec python main.py "$@"
