#!/bin/sh
set -eu
psql -v ON_ERROR_STOP=1 --username "$POSTGRES_USER" --dbname "$POSTGRES_DB" -v pass="$RUNTIME_PASSWORD" <<'SQL'
SELECT NOT EXISTS (SELECT FROM pg_roles WHERE rolname='gateway_runtime') AS missing \gset
\if :missing
CREATE ROLE gateway_runtime LOGIN PASSWORD :'pass';
\endif
REVOKE CREATE ON SCHEMA public FROM PUBLIC;
SQL
