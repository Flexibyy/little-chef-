#!/usr/bin/env bash
# Testsystem: Unit-Tests + End-to-End-Test auf simulierten Würfelbewegungen, danach Benchmark.
set -euo pipefail
cd "$(dirname "$0")/.."
if [ -f .venv/bin/activate ]; then
  # shellcheck disable=SC1091
  source .venv/bin/activate
fi
python -m pytest tests -q
python main.py --benchmark "${1:-5}"
