#!/bin/sh
set -eu
root=$(CDPATH= cd -- "$(dirname -- "$0")/.." && pwd)
if [ -f "$root/manifests/release.json" ]; then
    root="$root/source/ECO-Cloud"
fi
runner=${ECO_PYTHON:-python3}
if [ -z "${ECO_PYTHON:-}" ] && [ -x "$root/.venv/bin/python" ]; then
    runner="$root/.venv/bin/python"
fi
exec "$runner" -B "$root/scripts/provision.py" models "$@"
