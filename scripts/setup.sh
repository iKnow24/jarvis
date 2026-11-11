#!/bin/bash
# One-time setup: install the brain's Python deps into agent/.venv (uv), run the offline tests, build the app.
set -euo pipefail
REPO="$(cd "$(dirname "$0")/.." && pwd)"
cd "$REPO/agent"
uv sync
.venv/bin/python -m unittest discover -s tests
"$REPO/scripts/build_app.sh"
echo
echo "Done. Start it with:  open \"$REPO/build/Jarvis.app\""
