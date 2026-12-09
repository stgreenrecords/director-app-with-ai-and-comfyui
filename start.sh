#!/usr/bin/env bash
# Starts Director and keeps it running. Director asks for a restart with exit code 75 (after the guided setup
# changed its settings, for example); then it is started again without opening a second browser tab.
#
#   ./start.sh                start and open the browser
#   ./start.sh --no-browser   start without opening the browser
set -u
app="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cd "$app"
python="$app/.venv/bin/python"
if [ ! -x "$python" ]; then
  echo "Director is not installed yet. Running the installer first..."
  "$app/install.sh" --no-start || exit 1
fi
export PYTHONUTF8=1 PYTHONIOENCODING=utf-8
extra=("$@")
while true; do
  "$python" "$app/server/main.py" ${extra[@]+"${extra[@]}"}
  code=$?
  [ "$code" -ne 75 ] && exit "$code"
  echo "Director is restarting with its new settings..."
  case " ${extra[*]-} " in *" --no-browser "*) ;; *) extra+=("--no-browser") ;; esac
  sleep 1
done
