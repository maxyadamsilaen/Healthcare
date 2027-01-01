#!/bin/sh
# A private tmpfs audit DB. Never reset another project's testdb.
set -eu
cd ../local-llm-gateway
if ! test -f .env || ! test -x .tools/dbmate || ! test -x .venv/bin/python; then make bootstrap; fi
. ./.env
mkdir -p .run
sed 's/127.0.0.1:55433:5432/127.0.0.1:55441:5432/' compose.yaml > .run/clinical-audit.yaml
grep -q '127.0.0.1:55441:5432' .run/clinical-audit.yaml
audit_compose() {
    docker compose --project-name clinical-audit --env-file .env -f .run/clinical-audit.yaml "$@"
}
audit_compose up --no-recreate -d --wait testdb
test "$(audit_compose port testdb 5432)" = "127.0.0.1:55441"
audit_compose exec -T testdb sh < scripts/init.sh
export DATABASE_URL="postgres://gateway_test_owner:$TEST_PASSWORD@127.0.0.1:55441/gateway_test?sslmode=disable"
.tools/dbmate --no-dump-schema -d migrations migrate
