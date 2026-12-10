#!/usr/bin/env bash
# JournalBrief setup (macOS / Linux).
# Creates .venv, installs dependencies, and bootstraps config.toml + .env.
set -euo pipefail
cd "$(dirname "$0")"

PY=""
if command -v python3 >/dev/null 2>&1; then
    PY="python3"
elif command -v python >/dev/null 2>&1; then
    PY="python"
fi

if [ -z "$PY" ]; then
    echo "Python 3.9+ was not found."
    echo "Install it from https://www.python.org/downloads/ and run this script again."
    exit 1
fi

echo "Using $($PY --version)"

if [ ! -d .venv ]; then
    echo "Creating virtual environment in .venv ..."
    "$PY" -m venv .venv
fi

echo "Installing dependencies ..."
.venv/bin/python -m pip install --upgrade pip >/dev/null
.venv/bin/python -m pip install -r requirements.txt

if [ ! -f config.toml ]; then
    cp config.example.toml config.toml
    echo "Created config.toml from the template - edit it to set keywords/feeds."
fi

if [ ! -f .env ]; then
    cp .env.example .env
    echo "Created .env - add your API key to it."
fi

chmod +x run.sh 2>/dev/null || true

echo
echo "Running self-check ..."
set +e
.venv/bin/python journalbrief.py --check --no-analysis
RC=$?
set -e

echo
echo "Setup finished."
echo "  1. Edit config.toml (keywords, feeds, schedule, proxy)."
echo "  2. Put your API key in .env."
echo "  3. Start a run:  ./run.sh"
exit $RC
