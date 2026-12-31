#!/bin/sh
set -eu
id=$(docker compose ps -aq testdb)
if test -n "$id";then
 test "$(docker inspect -f '{{index .Config.Labels "com.docker.compose.project"}}/{{index .Config.Labels "com.docker.compose.service"}}' "$id")" = local-llm-gateway/testdb
 docker inspect -f '{{range .Config.Env}}{{println .}}{{end}}' "$id" | grep -qx 'POSTGRES_DB=gateway_test'
 docker inspect -f '{{json .HostConfig.Tmpfs}}' "$id"|grep -q '/var/lib/postgresql/data'
 docker compose rm -sf testdb
fi
sh scripts/db.sh testdb
