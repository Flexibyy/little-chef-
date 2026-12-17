#!/usr/bin/env bash
# Installation (Linux / macOS): virtuelle Umgebung + Abhängigkeiten.
set -euo pipefail
cd "$(dirname "$0")/.."
PY=${PYTHON:-python3}
"$PY" -m venv .venv
# shellcheck disable=SC1091
source .venv/bin/activate
python -m pip install --upgrade pip
python -m pip install -r requirements.txt
echo
echo "Installation abgeschlossen. Start mit:  ./scripts/run.sh   (Demo ohne Hardware: ./scripts/run.sh --simulate)"
echo "Hinweis Linux: fuer das Mikrofon wird PortAudio benoetigt (z. B. 'sudo apt install libportaudio2')."
