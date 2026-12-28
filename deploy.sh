#!/bin/sh
# The signed installer has its own launcher. This one serves Git and source archives.
set -eu
root=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
if [ -f "$root/SOURCE_COMMIT" ] || [ ! -e "$root/.git" ]; then
    (cd "$root" && sha256sum --quiet --strict -c SHA256SUMS)
    set -- --portable "$@"
fi
exec "$root/scripts/deploy.sh" "$@"
