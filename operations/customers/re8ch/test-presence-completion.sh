#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")"
timeout 10s docker info >/dev/null
name="eighti-completion-$RANDOM-$RANDOM"
cleanup(){ original=$?; timeout 20s docker rm -f "$name" >/dev/null 2>&1 || exit 1; exit "$original"; }
image=$(python3 ../../ci_image.py public.ecr.aws/docker/library/postgres@sha256:10a5c69a83035ab5239f5620d708520e8b28f5aa1f2b20143e6024532edadfb5)
timeout 45s docker run --pull=never -d --name "$name" -e POSTGRES_HOST_AUTH_METHOD=trust "$image" >/dev/null
trap cleanup EXIT
for i in {1..100}; do timeout 3s docker exec "$name" pg_isready -h 127.0.0.1 -U postgres >/dev/null 2>&1 && break; sleep .1; done
sql(){ timeout 30s docker exec -i "$name" psql -X -v ON_ERROR_STOP=1 -U "${1:-supabase_admin}" -d re8ch_billing >/dev/null; }
timeout 10s docker exec -i "$name" psql -X -v ON_ERROR_STOP=1 -U postgres >/dev/null <<'SQL'
CREATE ROLE supabase_admin LOGIN CREATEROLE NOSUPERUSER NOCREATEDB NOREPLICATION NOBYPASSRLS;
CREATE ROLE mcp_catalog_runtime LOGIN NOINHERIT NOSUPERUSER NOCREATEDB NOCREATEROLE NOREPLICATION NOBYPASSRLS;
CREATE DATABASE re8ch_billing OWNER supabase_admin;
SQL
for plan in 8i-database.sql 8i-catalog.sql; do { echo BEGIN\;; cat "$plan"; echo COMMIT\;; } | sql; done
sql mcp_catalog_runtime <<'SQL'
INSERT INTO eighti.agent_sessions(session_ref,tenant,subject,display_name,activity_category,expires_at) VALUES('retained-session','synthetic','owner','retained','testing',now()+interval '1 hour');
INSERT INTO eighti.catalog_revisions(owner_org,server_ref,revision_ref,definition,tools,created_by) VALUES('synthetic','fixture-server','rev_'||repeat('a',64),'{}','[{"name":"fixture"}]','owner');
SQL
reject(){
 if { echo BEGIN\;; cat 8i-presence-completion.sql; echo COMMIT\;; } | sql "${1:-supabase_admin}" 2>/dev/null; then echo 'unsafe completion plan accepted' >&2; exit 1; fi
}
# The runtime cannot execute the migration, even though it can read/write product data.
reject mcp_catalog_runtime
sql postgres <<'SQL'
SET ROLE eighti_owner;
CREATE TABLE eighti.foreign_fixture(id int);
SQL
reject
sql postgres <<'SQL'
SET ROLE eighti_owner;
DROP TABLE eighti.foreign_fixture;
ALTER TABLE eighti.agent_sessions ADD COLUMN reported_state text;
SQL
reject
sql postgres <<'SQL'
DO $$ BEGIN IF EXISTS(SELECT FROM pg_attribute WHERE attrelid='eighti.agent_sessions'::regclass AND attname='status_started_at' AND NOT attisdropped) THEN RAISE EXCEPTION 'partial plan did not roll back'; END IF; END $$;
SET ROLE eighti_owner;
ALTER TABLE eighti.agent_sessions DROP COLUMN reported_state;
GRANT USAGE ON SCHEMA eighti TO PUBLIC;
SQL
# Reproduce production: executor has role administration but no schema USAGE.
sql postgres <<'SQL'
REVOKE USAGE ON SCHEMA eighti FROM PUBLIC;
SQL
{ echo BEGIN\;; cat 8i-presence-completion.sql; echo ROLLBACK\;; } | sql
# The rollback must leave both columns absent and role memberships intact.
sql <<'SQL'
DO $$ BEGIN
 IF EXISTS(SELECT FROM pg_attribute a JOIN pg_class c ON c.oid=a.attrelid JOIN pg_namespace n ON n.oid=c.relnamespace WHERE n.nspname='eighti' AND c.relname='agent_sessions' AND a.attname IN ('reported_state','status_started_at') AND NOT a.attisdropped) THEN RAISE EXCEPTION 'rehearsal did not roll back'; END IF;
END $$;
SQL
sql postgres <<'SQL'
SET ROLE eighti_owner;
GRANT USAGE ON SCHEMA eighti TO PUBLIC;
SQL
# An existing unrelated PUBLIC USAGE ACL is preserved, not silently repaired.
{ echo BEGIN\;; cat 8i-presence-completion.sql; echo COMMIT\;; } | sql
reject
sql mcp_catalog_runtime <<'SQL'
DO $$ BEGIN
 IF NOT EXISTS(SELECT FROM eighti.agent_sessions WHERE session_ref='retained-session' AND display_name='retained' AND reported_state='working' AND status_started_at IS NOT NULL) THEN RAISE EXCEPTION 'legacy session or defaults lost'; END IF;
 IF (SELECT count(*) FROM eighti.catalog_revisions)<>1 THEN RAISE EXCEPTION 'Catalog row changed'; END IF;
 IF pg_has_role(current_user,'eighti_owner','MEMBER') OR pg_has_role(current_user,'eighti_migrator','MEMBER') OR has_schema_privilege(current_user,'eighti','CREATE') THEN RAISE EXCEPTION 'runtime gained DDL'; END IF;
END $$;
UPDATE eighti.agent_sessions SET reported_state='idle' WHERE session_ref='retained-session';
SQL
sql <<'SQL'
DO $$ BEGIN
 IF NOT has_schema_privilege('public','eighti','USAGE') THEN RAISE EXCEPTION 'pre-existing ACL lost'; END IF;
 IF EXISTS(SELECT FROM pg_auth_members WHERE roleid='eighti_owner'::regrole AND member=current_user::regrole AND grantor=current_user::regrole) THEN RAISE EXCEPTION 'temporary authority survived'; END IF;
 IF (SELECT count(*) FROM pg_attribute WHERE attrelid='eighti.agent_sessions'::regclass AND attname IN ('reported_state','status_started_at') AND attnotnull AND NOT attisdropped)<>2 THEN RAISE EXCEPTION 'presence columns not complete'; END IF;
END $$;
SQL
echo 'PASS: PG18 nonsuper 001→003→002 completion, preserved rows/ACL/roles, runtime DML/DDL denial, partial/foreign/replay rollback'
