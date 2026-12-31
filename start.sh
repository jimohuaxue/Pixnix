#!/usr/bin/env bash
set -eu
cd -- "$(dirname -- "$0")"
umask 077
if [ ! -f dist/index.html ] || [ ! -x .venv/bin/uvicorn ]; then
  printf '请先运行 ./setup.sh\n' >&2; exit 1
fi
http_base_file="${PIXNIX_MODEL_HOME:-${PIXNIX_HOME:-data}}/http-base"
if [[ -z ${PIXNIX_HTTP_BASE+x} && -r $http_base_file ]]; then
  export PIXNIX_HTTP_BASE="$(<"$http_base_file")"
fi
opts=(--port "${PIXNIX_PORT:-7331}")
if [[ ${1:-} == --word ]]; then
  : "${PIXNIX_CERT:?请设置 PIXNIX_CERT 为受信任的 localhost 证书路径}"
  : "${PIXNIX_KEY:?请设置 PIXNIX_KEY 为证书私钥路径}"
  opts=(--port 7343 --ssl-keyfile "$PIXNIX_KEY" --ssl-certfile "$PIXNIX_CERT")
fi
exec .venv/bin/uvicorn pixnix.app:create_app --factory --host 127.0.0.1 --no-access-log --no-proxy-headers "${opts[@]}"
