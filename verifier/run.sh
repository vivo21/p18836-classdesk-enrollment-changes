#!/usr/bin/env sh
set -eu
root="$(CDPATH= cd -- "$(dirname -- "$0")/.." && pwd)"
if [ -x "$root/.venv/bin/python" ]; then
  python_bin="$root/.venv/bin/python"
elif [ -x "$root/.venv/Scripts/python.exe" ]; then
  python_bin="$root/.venv/Scripts/python.exe"
else
  python_bin="python"
fi
cd "$root"
exec "$python_bin" verifier/run.py "$@"
