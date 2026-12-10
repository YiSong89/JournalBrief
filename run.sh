#!/usr/bin/env bash
# JournalBrief launcher (macOS / Linux).
# Usage:
#   ./run.sh                 one run
#   ./run.sh --check         validate setup
#   ./run.sh --schedule      run daily at [schedule].time
#   ./run.sh --stats         show run history
cd "$(dirname "$0")" || exit 1

if [ -x .venv/bin/python ]; then
    PY=".venv/bin/python"
else
    echo "Note: .venv not found, using system python3."
    echo "      Run ./setup.sh first if dependencies are missing."
    PY="python3"
fi

"$PY" journalbrief.py "$@"
RC=$?

# Keep the window open when launched by double-click (no arguments).
if [ "$#" -eq 0 ] && [ -t 0 ]; then
    echo
    read -r -p "Press Enter to close..." _
fi

exit $RC
