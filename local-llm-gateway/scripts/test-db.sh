#!/bin/sh
# Private tmpfs PostgreSQL. Never recreate or remove a running database.
set -eu
port=${LAB_TEST_PORT:-55452}
case "$port" in 55[4-9][0-9][0-9]) ;; *) exit 1;; esac
test "$port" -ge 55442
file=".run/audit-$port.env"
mkdir -p .run
if ! test -f "$file"; then
    .venv/bin/python - "$file" <<'PY'
import sys,os,secrets
os.umask(0o077)
with open(sys.argv[1],"x") as f:
    for key in ("TEST_PASSWORD","TEST_RUNTIME"):
        print(key+"="+secrets.token_hex(32),file=f)
PY
fi
unset TEST_PASSWORD TEST_RUNTIME
. "./$file"
export TEST_PASSWORD TEST_RUNTIME LAB_TEST_PORT="$port"
audit_compose() {
 docker compose --env-file "$file" --project-name "healthcare-audit-$port" "$@"
}
audit_compose up -d --no-recreate --wait testdb
test "$(audit_compose port testdb 5432)" = "127.0.0.1:$port"
audit_compose exec -T testdb sh -c 'PGPASSWORD="$POSTGRES_PASSWORD" psql -h 127.0.0.1 -U gateway_test_owner -d gateway_test -Atc "SELECT current_database(),current_user,pg_get_userbyid(datdba) FROM pg_database WHERE datname=current_database()"' | grep -qx 'gateway_test|gateway_test_owner|gateway_test_owner'
audit_compose exec -T testdb sh <scripts/init.sh
export DATABASE_URL="postgres://gateway_test_owner:$TEST_PASSWORD@127.0.0.1:$port/gateway_test?sslmode=disable"
.tools/dbmate --no-dump-schema -d migrations migrate
.tools/dbmate --no-dump-schema -d migrations migrate
