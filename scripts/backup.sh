#!/bin/sh
set -eu
root=$(CDPATH= cd -- "$(dirname -- "$0")/.." && pwd)
action=$(basename -- "$0" .sh)
runner=${ECO_PYTHON:-python3}
if [ -z "${ECO_PYTHON:-}" ] && [ -x "$root/.venv/bin/python" ]; then runner="$root/.venv/bin/python"; fi
exec "$runner" "$root/scripts/ops.py" "$action" "$@"
