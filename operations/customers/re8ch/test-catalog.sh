#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")"
timeout 5s docker version --format '{{.Server.Version}}' >/dev/null
name="eighti-catalog-test-$RANDOM-$RANDOM"
cleanup(){ original=$?; if ! timeout 20s docker rm -f "$name" >/dev/null 2>&1; then echo 'Catalog fixture cleanup failed' >&2; exit 1; fi; exit "$original"; }
image=$(python3 ../../ci_image.py public.ecr.aws/docker/library/postgres@sha256:10a5c69a83035ab5239f5620d708520e8b28f5aa1f2b20143e6024532edadfb5)
timeout 45s docker run --pull=never -d --name "$name" -e POSTGRES_HOST_AUTH_METHOD=trust "$image" >/dev/null
trap cleanup EXIT
for i in {1..100}; do timeout 3s docker exec "$name" pg_isready -h 127.0.0.1 -U postgres >/dev/null 2>&1 && break; sleep .1; done
sql(){ timeout 20s docker exec -i "$name" psql -X -v ON_ERROR_STOP=1 -U "${1:-supabase_admin}" -d re8ch_billing >/dev/null; }
timeout 10s docker exec -i "$name" psql -X -v ON_ERROR_STOP=1 -U postgres >/dev/null <<'SQL'
CREATE ROLE supabase_admin LOGIN CREATEROLE NOSUPERUSER NOCREATEDB NOREPLICATION NOBYPASSRLS;
CREATE ROLE mcp_catalog_runtime LOGIN NOINHERIT NOSUPERUSER NOCREATEDB NOCREATEROLE NOREPLICATION NOBYPASSRLS;
CREATE DATABASE re8ch_billing OWNER supabase_admin;
SQL
for plan in 8i-database.sql 8i-presence.sql; do { echo BEGIN\;; cat "$plan"; echo COMMIT\;; } | sql; done
sql mcp_catalog_runtime <<'SQL'
INSERT INTO eighti.agent_sessions(session_ref,tenant,subject,display_name,activity_category,expires_at) VALUES('catalog-preserve','synthetic','owner','preserved','testing',now()+interval '1 hour');
SQL
# Accepted legacy ACL/membership variants must not be silently repaired by 003.
reject_plan(){
 if { echo BEGIN\;; cat 8i-catalog.sql; echo COMMIT\;; } | sql 2>/dev/null; then echo "unsafe Catalog plan accepted: $1" >&2; exit 1; fi
 sql postgres <<'SQL'
DO $$ BEGIN IF to_regclass('eighti.catalog_revisions') IS NOT NULL THEN RAISE EXCEPTION 'failed plan retained new tables'; END IF; END $$;
SQL
}
sql postgres <<'SQL'
GRANT USAGE ON SCHEMA eighti TO PUBLIC;
SQL
reject_plan public-schema-usage
sql postgres <<'SQL'
REVOKE USAGE ON SCHEMA eighti FROM PUBLIC;
SQL
sql <<'SQL'
REVOKE eighti_owner FROM eighti_migrator;
SQL
reject_plan missing-migrator-edge
sql <<'SQL'
GRANT eighti_owner TO eighti_migrator WITH ADMIN FALSE, INHERIT FALSE, SET TRUE GRANTED BY CURRENT_USER;
SQL
# A partial Catalog is rejected before the role/bootstrap helper executes.
# The baseline guard must reject unexpected product-owned objects as well.
sql postgres <<'SQL'
CREATE TABLE eighti.catalog_heads(unreviewed int);
ALTER TABLE eighti.catalog_heads OWNER TO eighti_owner;
SQL
if { echo BEGIN\;; cat 8i-catalog.sql; echo COMMIT\;; } | sql 2>/dev/null; then echo 'partial Catalog accepted' >&2; exit 1; fi
sql postgres <<'SQL'
DROP TABLE eighti.catalog_heads;
SQL
{ echo BEGIN\;; cat 8i-catalog.sql; echo COMMIT\;; } | sql
# One-time SQL cannot be replayed; governed idempotency is the retry mechanism.
if { echo BEGIN\;; cat 8i-catalog.sql; echo COMMIT\;; } | sql 2>/dev/null; then echo 'unguarded Catalog replay accepted' >&2; exit 1; fi
sql mcp_catalog_runtime <<'SQL'
DO $$ BEGIN
 IF (SELECT display_name FROM eighti.agent_sessions WHERE session_ref='catalog-preserve')<>'preserved' THEN RAISE EXCEPTION 'legacy row lost'; END IF;
 IF has_schema_privilege(current_user,'eighti','CREATE') OR pg_has_role(current_user,'eighti_owner','MEMBER') OR pg_has_role(current_user,'eighti_migrator','MEMBER') THEN RAISE EXCEPTION 'runtime gained migration authority'; END IF;
 BEGIN CREATE TABLE eighti.forbidden_catalog(x int); RAISE EXCEPTION 'runtime DDL allowed'; EXCEPTION WHEN insufficient_privilege THEN NULL; END;
END $$;
INSERT INTO eighti.catalog_revisions(owner_org,server_ref,revision_ref,definition,tools,created_by) VALUES('synthetic','fixture','rev_'||repeat('a',64),'{}','[{"name":"test"}]','fixture');
INSERT INTO eighti.catalog_heads(owner_org,server_ref,revision_ref,active) VALUES('synthetic','fixture','rev_'||repeat('a',64),true);
INSERT INTO eighti.catalog_audiences(owner_org,server_ref,revision_ref,audience_org) VALUES('synthetic','fixture','rev_'||repeat('a',64),'synthetic');
UPDATE eighti.catalog_heads SET sequence=sequence+1 WHERE owner_org='synthetic';
DELETE FROM eighti.catalog_audiences WHERE owner_org='synthetic';
DELETE FROM eighti.catalog_heads WHERE owner_org='synthetic';
DELETE FROM eighti.catalog_revisions WHERE owner_org='synthetic';
SQL
sql <<'SQL'
DO $$ BEGIN
 IF pg_has_role(current_user,'eighti_owner','USAGE') OR pg_has_role(current_user,'eighti_owner','SET') THEN RAISE EXCEPTION 'temporary executor authority survived'; END IF;
 IF (SELECT count(*) FROM pg_tables WHERE schemaname='eighti' AND tableowner='eighti_owner')<>8 THEN RAISE EXCEPTION 'wrong table custody'; END IF;
END $$;
SQL
echo 'PASS: actual PG18 nonsuper 003, legacy row/ACL preservation, runtime Catalog DML and denied DDL, partial/replay rollback, temporary owner removal'
