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
image='postgres@sha256:10a5c69a83035ab5239f5620d708520e8b28f5aa1f2b20143e6024532edadfb5'
timeout 45s docker run -d --name "$name" -e POSTGRES_HOST_AUTH_METHOD=trust -p 127.0.0.1::5432 "$image" >/dev/null
trap cleanup EXIT
for i in {1..100}; do timeout 3s docker exec "$name" pg_isready -h 127.0.0.1 -U postgres >/dev/null 2>&1 && break; sleep .1; done
timeout 10s docker exec "$name" createdb -U postgres eighti_test
timeout 10s docker exec -i "$name" psql -X -v ON_ERROR_STOP=1 -U postgres -d eighti_test >/dev/null <<'SQL'
CREATE ROLE eighti_migrator LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOREPLICATION NOBYPASSRLS;
GRANT CREATE ON DATABASE eighti_test TO eighti_migrator;
SQL
timeout 15s docker exec -i "$name" psql -X -v ON_ERROR_STOP=1 -U eighti_migrator -d eighti_test < migrations/001_product.sql >/dev/null
timeout 15s docker exec -i "$name" psql -X -v ON_ERROR_STOP=1 -U postgres -d eighti_test >/dev/null <<'SQL'
CREATE ROLE re8ch_billing_owner;
CREATE ROLE re8ch_billing_migrator;
CREATE ROLE billing_commerce_runtime;
GRANT re8ch_billing_owner TO re8ch_billing_migrator;
GRANT billing_commerce_runtime TO re8ch_billing_migrator WITH ADMIN OPTION;
ALTER DATABASE eighti_test OWNER TO re8ch_billing_owner;
CREATE ROLE eighti_runtime LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOREPLICATION NOBYPASSRLS;
GRANT USAGE ON SCHEMA eighti TO eighti_runtime;
GRANT SELECT,INSERT,UPDATE,DELETE ON ALL TABLES IN SCHEMA eighti TO eighti_runtime;
SQL
for migration in ../../operations/migrations/fixtures/catalog-v2.sql ../../operations/migrations/catalog-audience-v3/migration.sql ../../operations/migrations/catalog-notifications-v1/migration.sql; do
 timeout 20s docker exec -i "$name" psql -X -v ON_ERROR_STOP=1 -U postgres -d eighti_test < "$migration" >/dev/null
done
timeout 10s docker exec -i "$name" psql -X -v ON_ERROR_STOP=1 -U postgres -d eighti_test >/dev/null <<'SQL'
GRANT billing_commerce_runtime TO eighti_runtime;
SQL
timeout 15s docker exec -i "$name" psql -X -v ON_ERROR_STOP=1 -U eighti_migrator -d eighti_test < migrations/002_presence.sql >/dev/null
port=$(timeout 5s docker port "$name" 5432/tcp | sed 's/.*://')
export EIGHTI_TEST_DATABASE_URL="postgres://eighti_runtime@127.0.0.1:$port/eighti_test?sslmode=disable"
export EIGHTI_TEST_ADMIN_DATABASE_URL="postgres://postgres@127.0.0.1:$port/eighti_test?sslmode=disable"
go test -race -count=1 ./...
python3 generate_openapi.py --check
python3 -m pytest qa -q
