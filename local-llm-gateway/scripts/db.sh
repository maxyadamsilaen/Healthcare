#!/bin/sh
set -eu
DB_PASSWORD=${DB_PASSWORD:-$(.venv/bin/python -c 'from dotenv import dotenv_values; print(dotenv_values(".env",interpolate=False).get("DB_PASSWORD") or "")')}
test -n "$DB_PASSWORD"
docker compose up --no-recreate -d --wait db
docker compose exec -T db sh < scripts/init.sh
export DATABASE_URL="postgres://gateway_owner:$DB_PASSWORD@127.0.0.1:55432/gateway_demo?sslmode=disable"
.tools/dbmate --no-dump-schema -d migrations migrate
