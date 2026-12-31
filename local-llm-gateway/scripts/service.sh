#!/bin/sh
set -eu
mkdir -p .run
export PYTHONPATH=src:.
api=8000
fixture=8111
prefix=
if [ "${ISOLATED_LAB:-0}" = 1 ];then
 api=18000
 fixture=18111
 prefix=isolated-
fi
stop(){
 if test -f .run/$1.pid; then
 pid=$(cat .run/$1.pid)
 if ps -p "$pid" -o command= | grep -F "$PWD/.venv/bin/python -m uvicorn" | grep -q " --port $2 "; then
 kill "$pid"
 for i in $(seq 1 30); do kill -0 "$pid" 2>/dev/null || break; sleep 1; done
 fi
 rm .run/$1.pid
 fi
}
start(){
 stop "$1" "$2"
 .venv/bin/python - "$1" "$2" "$3" <<'PYTHON'
import subprocess,sys,socket
from pathlib import Path
name,port,factory=sys.argv[1:]
with socket.socket() as probe:
    probe.bind(("127.0.0.1",int(port)))
with open(f".run/{name}.log","w") as log:
    child=subprocess.Popen([sys.executable,"-m","uvicorn",factory,"--port",port,"--factory","--no-access-log","--log-level","warning"],stdin=subprocess.DEVNULL,stdout=log,stderr=subprocess.STDOUT,start_new_session=True)
Path(f".run/{name}.pid").write_text(str(child.pid))
PYTHON
 for i in $(seq 1 180); do
 if curl -sf --noproxy '*' http://127.0.0.1:$2/$4 >/dev/null; then return; fi
 kill -0 "$(cat .run/$1.pid)" || break
 sleep 1
 done
 echo "readiness failed: .run/$1.log";exit 1
}
stop "${prefix}gateway" "$api"
stop "${prefix}fixture" "$fixture"
if [ "$1" = down ];then exit;fi
. ./.env
export MODE="$1" CLIENT_A_KEY CLIENT_B_KEY DATABASE_URL="postgres://gateway_runtime:$RUNTIME_PASSWORD@127.0.0.1:55432/gateway_demo?sslmode=disable"
if [ -n "$prefix" ];then
 export DATABASE_URL="postgres://gateway_runtime:$TEST_RUNTIME@127.0.0.1:55433/gateway_test?sslmode=disable"
fi
if [ "$1" = offline ];then start "${prefix}fixture" "$fixture" tests.fixtures.provider:fixture v1/models;fi
start "${prefix}gateway" "$api" gateway.interface.api:create health/readiness
