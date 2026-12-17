#!/usr/bin/env bash
# Disposable local integration lab, not a production identity or control plane.
set -euo pipefail
cd "$(dirname "$0")"
dir=$(mktemp -d /tmp/eighti-universe.XXXXXXXX)
initdb -A trust -D "$dir/pg" >/dev/null
pg_ctl -D "$dir/pg" -l "$dir/log" -o "-k $dir -h '' -p 58742" start
cleanup(){
  pg_ctl -D "$dir/pg" -m fast stop
  rm -rf -- "$dir"
}
trap cleanup EXIT
for db in world_lab world_check; do
  createdb -h "$dir" -p 58742 "$db"
  for migration in migrations/00*.sql; do
    psql -X -v ON_ERROR_STOP=1 -h "$dir" -p 58742 "$db" -f "$migration" >/dev/null
  done
done
WORLD_CHECK_SOCKET=$dir go test -count=1 -run '^TestWorldAuthorizationAndDelivery$' .
echo 'http://127.0.0.1:8766/universe/'
WORLD_TEST_SOCKET=$dir go test -count=1 -timeout 0 -v -run '^TestWorldLocal$' .
