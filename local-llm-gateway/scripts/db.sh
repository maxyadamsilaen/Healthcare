#!/bin/sh
set -eu
. ./.env
case "$1" in
db) url="gateway_owner:$DB_PASSWORD@127.0.0.1:55432/gateway_demo";;
testdb) url="gateway_test_owner:$TEST_PASSWORD@127.0.0.1:55433/gateway_test";;
*) exit 1;;
esac
docker compose up -d --wait "$1"
docker compose exec -T "$1" sh < scripts/init.sh
export DATABASE_URL="postgres://$url?sslmode=disable"
for n in 1 2; do
 .tools/dbmate --no-dump-schema -d migrations migrate
done
