#!/usr/bin/env bash
# run.sh — convenience wrapper: `bash run.sh test|scan|quick|help`
# Uses the repo venv (.venv) if present, otherwise system python3.
set -euo pipefail
cd "$(dirname "$0")"

PY=python3
if [ -x .venv/bin/python ]; then PY=.venv/bin/python; fi

case "${1:-help}" in
  test)   exec "$PY" -m unittest discover -s tests -v ;;
  scan)   exec "$PY" main.py "${@:2}" ;;
  quick)  exec "$PY" main.py --tickers AAPL,MSFT,V,MA,NOW "${@:2}" ;;
  help|*) exec "$PY" main.py --help ;;
esac
