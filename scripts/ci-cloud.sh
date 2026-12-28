#!/usr/bin/env bash
# Run from the repository root as an unprivileged Linux user.
set -euo pipefail
umask 077
pgbin=${PGBIN:-/usr/lib/postgresql/16/bin}
test -x "$pgbin/initdb"
work=$(mktemp -d "${RUNNER_TEMP:-${TMPDIR:-/tmp}}/cloud-ci.XXXXXXXX")
cleanup() {
    if [[ -f "$work/pg/postmaster.pid" ]]; then
        "$pgbin/pg_ctl" -D "$work/pg" -m fast -w stop || return 1
    fi
    rm -rf -- "$work"
}
trap cleanup EXIT
mkdir "$work"/{home,tmp,socket}
reader=${DESKBOX_READER:-"$PWD/local-agent/bin/Release/net8.0/DeskBox.Reader.dll"}
test -f "$reader"
"$pgbin/initdb" --auth-local=trust --auth-host=reject --encoding=UTF8 --no-locale -U cloudtest -D "$work/pg"
"$pgbin/pg_ctl" -D "$work/pg" -l "$work/postgres.log" -o "-c listen_addresses='' -k '$work/socket'" -w start
isolated() {
    env -i PATH="$PATH" HOME="$work/home" TMPDIR="$work/tmp" LC_ALL=C.UTF-8 \
        PYTHONPATH="$PWD/tests/offline" PYTHONDONTWRITEBYTECODE=1 COVERAGE_FILE="$work/.coverage" \
        DESKBOX_DOTNET="$(command -v dotnet)" DESKBOX_READER="$reader" DOTNET_CLI_TELEMETRY_OPTOUT=1 \
        ECO_TEST_PG_URL="postgresql://cloudtest@/postgres?host=$work/socket" "$@"
}
isolated python -m coverage run -m unittest discover -s tests -v 2>&1 | tee "$work/tests.log"
grep -Eq '^Ran [1-9][0-9]* tests in ' "$work/tests.log"
grep -qx 'OK' "$work/tests.log"
isolated python -m coverage report --fail-under=82
