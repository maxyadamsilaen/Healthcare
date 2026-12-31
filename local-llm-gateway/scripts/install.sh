#!/bin/sh
set -eu
mkdir -p .tools/bin
if ! test -x .tools/bin/uv; then
 if command -v uv >/dev/null;then ln -s "$(command -v uv)" .tools/bin/uv
 else python3 -m pip install --target .tools uv==0.14.0;fi
fi
.tools/bin/uv sync --frozen --python 3.11
if [ "${1:-}" = unit ];then exit;fi
if ! test -x .tools/dbmate;then
 case "$(uname -s)" in Darwin) os=macos;;Linux) os=linux;;*) exit 1;;esac
 case "$(uname -m)" in x86_64) arch=amd64;;aarch64|arm64) arch=arm64;;*) exit 1;;esac
 curl -fsSL "https://github.com/amacneil/dbmate/releases/download/v2.39.0/dbmate-$os-$arch" -o .tools/dbmate
 chmod +x .tools/dbmate
fi
.venv/bin/python scripts/bootstrap.py
