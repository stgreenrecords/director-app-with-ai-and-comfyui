#!/usr/bin/env bash
# Director installer for macOS and Linux.
# Creates Director's own Python environment (.venv) in this folder, installs its libraries and starts Director.
# The guided setup in the browser does everything else. Nothing outside this folder is changed.
#
#   ./install.sh             install and start
#   ./install.sh --no-start  install only
set -euo pipefail
app="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cd "$app"

find_python() {
  for name in python3.13 python3.12 python3.11 python3.14 python3 python; do
    if command -v "$name" >/dev/null 2>&1 &&
       "$name" -c 'import sys; sys.exit(0 if sys.version_info >= (3, 11) else 1)' 2>/dev/null; then
      command -v "$name"
      return 0
    fi
  done
  return 1
}

echo
echo "Director installer"
echo "Folder: $app"

if [ ! -x "$app/.venv/bin/python" ]; then
  echo "[1/3] Looking for Python 3.11 or newer..."
  if ! python="$(find_python)"; then
    echo "Python 3.11 or newer was not found."
    echo "Install it (https://www.python.org/downloads/ or your package manager; on Debian/Ubuntu also python3-venv), then run this installer again."
    exit 1
  fi
  echo "      Using $python"
  echo "[2/3] Creating Director's own environment (.venv)..."
  "$python" -m venv "$app/.venv"
else
  echo "[1/3] Director's environment (.venv) already exists."
  echo "[2/3] Keeping it."
fi

echo "[3/3] Installing Director's libraries (a few minutes the first time)..."
"$app/.venv/bin/python" -m pip install --disable-pip-version-check --upgrade pip >/dev/null
"$app/.venv/bin/python" -m pip install --disable-pip-version-check -r "$app/requirements.txt"

chmod +x "$app/start.sh" 2>/dev/null || true
echo
echo "Director is installed."
echo "Start it with ./start.sh. The first start opens the guided setup in your browser:"
echo "connect Codex or Claude Code there, and the assistant sets up everything else with you."
if [ "${1:-}" != "--no-start" ]; then
  echo
  echo "Starting Director now..."
  exec "$app/start.sh"
fi
