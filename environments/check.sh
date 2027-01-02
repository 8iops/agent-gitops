#!/bin/bash
# Start one environment on plain Docker and on a local OpenSandbox server, and run its tests on both.
# Needs Docker, curl and `pip install -r environments/requirements.txt`. Usage: environments/check.sh dev
set -euo pipefail
environment="$(cd "$(dirname "$0")" && pwd)/$1"
work=$(mktemp -d)
export HARBOR_TELEMETRY=off OPENSANDBOX_DOMAIN=127.0.0.1:18080 OPENSANDBOX_API_KEY
export NO_PROXY="${NO_PROXY:+$NO_PROXY,}127.0.0.1" no_proxy="${no_proxy:+$no_proxy,}127.0.0.1"
OPENSANDBOX_API_KEY=$(python3 -c 'import secrets; print(secrets.token_hex(16))')
opensandbox-server init-config "$work/server.toml" --example docker >/dev/null
sed -i "s#^port = .*#port = 18080\napi_key = \"$OPENSANDBOX_API_KEY\"#; s#^path = .*#path = \"$work/server.db\"#" "$work/server.toml"
if [ -n "${OPENSANDBOX_EXECD_IMAGE:-}" ]; then
  sed -i "s#^execd_image = .*#execd_image = \"$OPENSANDBOX_EXECD_IMAGE\"#" "$work/server.toml"
fi
opensandbox-server --config "$work/server.toml" > "$work/server.log" 2>&1 &
server=$!
trap 'kill $server 2>/dev/null || true' EXIT
curl --silent --retry 30 --retry-delay 1 --retry-all-errors --output /dev/null http://127.0.0.1:18080/health

check() {
  harbor run -p "$environment" -a nop -e "$1" "${@:2}" -o "$work" --job-name "$1" -y > "$work/$1.log" 2>&1 || true
  reward=$(cat "$work/$1"/*/verifier/reward.txt 2>/dev/null || echo none)
  echo "$1: reward $reward"
  if [ "$reward" != 1 ]; then tail -n 60 "$work/$1.log"; tail -n 60 "$work/$1"/*/verifier/test-stdout.txt || true; return 1; fi
}
check docker & docker=$!
check opensandbox --ek protocol=http & opensandbox=$!
failed=0
wait $docker || failed=1
wait $opensandbox || { failed=1; tail -n 30 "$work/server.log"; }
exit $failed
