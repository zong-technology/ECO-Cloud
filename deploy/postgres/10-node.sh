#!/bin/sh
set -eu
ECO_PG_APP_PASSWORD="$(cat /run/secrets/pg_app)"
export ECO_PG_APP_PASSWORD
psql -v ON_ERROR_STOP=1 -U postgres -d eco_business <<'SQL'
\getenv app_password ECO_PG_APP_PASSWORD
CREATE ROLE eco_node LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE PASSWORD :'app_password';
ALTER DATABASE eco_business OWNER TO eco_node;
REVOKE CREATE ON SCHEMA public FROM PUBLIC;
SQL
