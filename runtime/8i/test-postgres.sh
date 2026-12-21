#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")"
timeout 5s docker info >/dev/null
name="eighti-test-$RANDOM-$RANDOM"
cleanup(){
 original=$?
 if ! timeout 20s docker rm -f "$name" >/dev/null 2>&1; then
  echo '8i disposable PostgreSQL cleanup failed; inspect the named local test container' >&2
  exit 1
 fi
 exit "$original"
}
image='public.ecr.aws/docker/library/postgres@sha256:10a5c69a83035ab5239f5620d708520e8b28f5aa1f2b20143e6024532edadfb5'
# Resolve the pinned image before starting the only test container.
alternate="docker.io/library/postgres@${image##*@}"
if ! timeout 5s docker image inspect "$image" >/dev/null 2>&1; then
 if timeout 5s docker image inspect "$alternate" >/dev/null 2>&1; then
  image="$alternate"
 elif pull_log=$(timeout 45s docker pull "$image" 2>&1); then
  printf '%s\n' "$pull_log"
 else
  printf '%s\n' "$pull_log" >&2
  if ! grep -Eiq 'toomanyrequests|too many requests|rate exceeded|(^|[^0-9])429([^0-9]|$)' <<<"$pull_log"; then
   exit 1
  fi
  image="$alternate"
  timeout 45s docker pull "$image"
 fi
fi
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
for migration in migrations/002_presence.sql migrations/003_catalog.sql migrations/004_meta.sql migrations/005_activity.sql migrations/006_inbox.sql migrations/007_delegated_reads.sql migrations/008_hive.sql migrations/009_history.sql; do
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
SQL
port=$(timeout 5s docker port "$name" 5432/tcp | sed 's/.*://')
export EIGHTI_TEST_DATABASE_URL="postgres://eighti_runtime@127.0.0.1:$port/eighti_test?sslmode=disable"
export EIGHTI_TEST_ADMIN_DATABASE_URL="postgres://postgres@127.0.0.1:$port/eighti_test?sslmode=disable"
go test -race -count=1 ./...
python3 generate_openapi.py --check
python3 -m pytest qa -q
