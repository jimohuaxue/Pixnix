#!/usr/bin/env bash
set -euo pipefail
cd -- "$(dirname -- "$0")"
umask 077
if [[ ${1:-} == --model ]]; then
  printf '无需下载本地模型，请运行 ./setup.sh，启动后在文献库左下角配置 API。\n' >&2
  exit 2
fi
if [[ ! -x .venv/bin/python ]]; then uv venv --python 3.12 .venv; fi
uv pip install --python .venv/bin/python -r requirements.txt
npm ci --no-audit --no-fund
npm run build
