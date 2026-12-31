#!/bin/sh
set -eu
if command -v uv >/dev/null;then UV=uv
elif test -x ../local-llm-gateway/.tools/bin/uv;then UV=../local-llm-gateway/.tools/bin/uv
else
 if ! test -x .tools/bin/uv;then python3 -m pip install --target .tools uv;fi
 UV=.tools/bin/uv
fi
"$UV" sync --frozen --python 3.11
mkdir -p reports
