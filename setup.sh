#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")"
if [[ -n "${CHESS_COACH_PYTHON:-}" ]]; then
  coach_python="$CHESS_COACH_PYTHON"
elif command -v python3.11 >/dev/null; then
  coach_python=python3.11
else
  coach_python=python3
fi
"$coach_python" -c 'import sys; sys.exit("Python 3.11 or newer is required.") if sys.version_info < (3, 11) else None'
"$coach_python" -m venv .venv
.venv/bin/python -m pip install --require-hashes -r requirements.lock
