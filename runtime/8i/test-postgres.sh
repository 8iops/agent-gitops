#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")"
# A cold runner can stall in client plugin discovery. Retry only the read-only
# probe on timeout, never the database setup, migration or tests.
if timeout 5s docker info >/dev/null; then
 echo '8i docker probe attempt=1 status=ready' >&2
else
 status=$?
 echo "8i docker probe attempt=1 exit=$status" >&2
 if [[ "$status" != 124 ]]; then exit "$status"; fi
 if timeout 20s docker info >/dev/null; then
  echo '8i docker probe attempt=2 status=recovered' >&2
 else
  status=$?
  echo "8i docker probe attempt=2 exit=$status status=held" >&2
  exit "$status"
 fi
fi
name="eighti-test-$RANDOM-$RANDOM"
reports=$(mktemp -d)
cleanup(){
 original=$?
 rm -rf "$reports"
 if ! timeout 20s docker rm -f "$name" >/dev/null 2>&1; then
  echo '8i disposable PostgreSQL cleanup failed; inspect the named local test container' >&2
  exit 1
 fi
 exit "$original"
}
image='public.ecr.aws/docker/library/postgres@sha256:10a5c69a83035ab5239f5620d708520e8b28f5aa1f2b20143e6024532edadfb5'
image=$(python3 ../../operations/ci_image.py "$image")
timeout 45s docker run --pull=never -d --name "$name" -e POSTGRES_HOST_AUTH_METHOD=trust -p 127.0.0.1::5432 "$image" >/dev/null
trap cleanup EXIT
for i in {1..100}; do timeout 3s docker exec "$name" pg_isready -h 127.0.0.1 -U postgres >/dev/null 2>&1 && break; sleep .1; done
timeout 10s docker exec "$name" createdb -U postgres eighti_test
timeout 10s docker exec -i "$name" psql -X -v ON_ERROR_STOP=1 -U postgres -d eighti_test >/dev/null <<'SQL'
CREATE ROLE eighti_migrator LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOREPLICATION NOBYPASSRLS;
GRANT CREATE ON DATABASE eighti_test TO eighti_migrator;
SQL
timeout 15s docker exec -i "$name" psql -X -v ON_ERROR_STOP=1 -U eighti_migrator -d eighti_test < migrations/001_product.sql >/dev/null
timeout 15s docker exec -i "$name" psql -X -v ON_ERROR_STOP=1 -U postgres -d eighti_test >/dev/null <<'SQL'
CREATE ROLE eighti_runtime LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOREPLICATION NOBYPASSRLS;
GRANT USAGE ON SCHEMA eighti TO eighti_runtime;
GRANT SELECT,INSERT,UPDATE,DELETE ON ALL TABLES IN SCHEMA eighti TO eighti_runtime;
SQL
for migration in migrations/002_presence.sql migrations/003_catalog.sql migrations/004_meta.sql migrations/005_activity.sql migrations/006_inbox.sql migrations/007_delegated_reads.sql migrations/008_hive.sql migrations/009_history.sql migrations/010_nodes.sql migrations/011_hive_origin.sql migrations/012_inbox_renewal.sql migrations/013_usage.sql; do
 timeout 15s docker exec -i "$name" psql -X -v ON_ERROR_STOP=1 -U eighti_migrator -d eighti_test < "$migration" >/dev/null
done
timeout 10s docker exec -i "$name" psql -X -v ON_ERROR_STOP=1 -U postgres -d eighti_test >/dev/null <<'SQL'
GRANT SELECT,INSERT,UPDATE,DELETE ON ALL TABLES IN SCHEMA eighti TO eighti_runtime;
REVOKE INSERT,UPDATE,DELETE ON eighti.meta_instances FROM eighti_runtime;
REVOKE UPDATE,DELETE ON eighti.agent_activity_events FROM eighti_runtime;
REVOKE INSERT,UPDATE,DELETE ON eighti.inbox_routes,eighti.inbox_grants FROM eighti_runtime;
REVOKE UPDATE,DELETE ON eighti.inbox_messages FROM eighti_runtime;
REVOKE SELECT,UPDATE,DELETE ON eighti.delegated_read_usage FROM eighti_runtime;
GRANT UPDATE (acked_at) ON eighti.inbox_messages TO eighti_runtime;
GRANT EXECUTE ON FUNCTION eighti.renew_inbox(text,text) TO eighti_runtime;
SQL
port=$(timeout 5s docker port "$name" 5432/tcp | sed 's/.*://')
export EIGHTI_TEST_DATABASE_URL="postgres://eighti_runtime@127.0.0.1:$port/eighti_test?sslmode=disable"
export EIGHTI_TEST_ADMIN_DATABASE_URL="postgres://postgres@127.0.0.1:$port/eighti_test?sslmode=disable"
# Run the normal suite once, with the disposable database already available.
go test -race -json -count=1 ./... >"$reports/go.jsonl" || {
 python3 -c 'import json,sys; [print(v["Output"],end="") for v in map(json.loads,sys.stdin) if "Output" in v]' <"$reports/go.jsonl"
 exit 1
}
# Compile the tagged build and run only its additional test cases.
tagged=$(awk '/^\/\/go:build providerqa$/{enabled[FILENAME]=1} enabled[FILENAME] && /^func Test/{split($2,a,"\\(");print a[1]}' ./*_test.go | paste -sd'|' -)
test -n "$tagged"
go test -tags providerqa -race -count=1 -run "^($tagged)$" ./...
python3 generate_openapi.py --check
python3 -m pytest qa -q --junitxml="$reports/pytest.xml"
python3 qa/baseline.py "$reports"
