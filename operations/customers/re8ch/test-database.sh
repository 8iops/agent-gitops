#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")"
timeout 5s docker version --format '{{.Server.Version}}' >/dev/null
name="eighti-customer-test-$RANDOM-$RANDOM"
cleanup(){ original=$?; if ! timeout 20s docker rm -f "$name" >/dev/null 2>&1; then echo 'customer DB fixture cleanup failed' >&2; exit 1; fi; exit "$original"; }
image=$(python3 ../../ci_image.py public.ecr.aws/docker/library/postgres@sha256:10a5c69a83035ab5239f5620d708520e8b28f5aa1f2b20143e6024532edadfb5)
timeout 45s docker run --pull=never -d --name "$name" -e POSTGRES_HOST_AUTH_METHOD=trust "$image" >/dev/null
trap cleanup EXIT
for i in {1..100}; do timeout 3s docker exec "$name" pg_isready -h 127.0.0.1 -U postgres >/dev/null 2>&1 && break; sleep .1; done
timeout 10s docker exec -i "$name" psql -X -v ON_ERROR_STOP=1 -U postgres >/dev/null <<'SQL'
CREATE ROLE supabase_admin LOGIN CREATEROLE NOSUPERUSER NOCREATEDB NOREPLICATION NOBYPASSRLS;
CREATE ROLE mcp_catalog_runtime LOGIN NOINHERIT NOSUPERUSER NOCREATEDB NOCREATEROLE NOREPLICATION NOBYPASSRLS;
CREATE DATABASE re8ch_billing OWNER supabase_admin;
SQL
for i in 1 2; do { echo BEGIN\;; cat 8i-database.sql; echo COMMIT\;; } | timeout 20s docker exec -i "$name" psql -X -v ON_ERROR_STOP=1 -U supabase_admin -d re8ch_billing >/dev/null; done
timeout 10s docker exec -i "$name" psql -X -v ON_ERROR_STOP=1 -U mcp_catalog_runtime -d re8ch_billing >/dev/null <<'SQL'
INSERT INTO eighti.agent_sessions(session_ref,tenant,subject,display_name,activity_category,expires_at) VALUES('pre-upgrade-fixture','customer','owner','preserve this row','testing',now()+interval '2 minutes');
SQL
# Separate additive upgrade, executed by the same nonsuper governed identity.
for i in 1 2; do { echo BEGIN\;; cat 8i-presence.sql; echo COMMIT\;; } | timeout 20s docker exec -i "$name" psql -X -v ON_ERROR_STOP=1 -U supabase_admin -d re8ch_billing >/dev/null; done
timeout 10s docker exec -i "$name" psql -X -v ON_ERROR_STOP=1 -U mcp_catalog_runtime -d re8ch_billing >/dev/null <<'SQL'
INSERT INTO eighti.agent_sessions(session_ref,tenant,subject,display_name,activity_category,expires_at) VALUES('fixture','customer','owner','测试','testing',now()+interval '2 minutes');
UPDATE eighti.agent_sessions SET display_name='updated' WHERE session_ref='fixture';
DELETE FROM eighti.agent_sessions WHERE session_ref='fixture';
DO $$ BEGIN
 IF (SELECT rolinherit FROM pg_roles WHERE rolname=current_user) THEN RAISE EXCEPTION 'customer login attribute changed'; END IF;
 IF NOT has_table_privilege(current_user,'eighti.operations','SELECT,INSERT,UPDATE,DELETE') OR has_schema_privilege(current_user,'eighti','CREATE') OR pg_has_role(current_user,'eighti_owner','MEMBER') OR pg_has_role(current_user,'eighti_migrator','MEMBER') THEN RAISE EXCEPTION 'invalid runtime boundary'; END IF;
 BEGIN CREATE TABLE eighti.forbidden(a int); RAISE EXCEPTION 'runtime DDL allowed'; EXCEPTION WHEN insufficient_privilege THEN NULL; END;
 BEGIN SET ROLE eighti_owner; RAISE EXCEPTION 'runtime owner switch allowed'; EXCEPTION WHEN insufficient_privilege THEN NULL; END;
END $$;
SQL
timeout 10s docker exec -i "$name" psql -X -v ON_ERROR_STOP=1 -U supabase_admin -d re8ch_billing >/dev/null <<'SQL'
DO $$ BEGIN
 IF pg_has_role(current_user,'eighti_owner','USAGE') OR pg_has_role(current_user,'eighti_owner','SET') THEN RAISE EXCEPTION 'creator inherited owner authority'; END IF;
 IF (SELECT count(*) FROM pg_tables WHERE schemaname='eighti' AND tableowner='eighti_owner')<>5 THEN RAISE EXCEPTION 'wrong table custody'; END IF;
END $$;
CREATE ROLE attacker;
GRANT eighti_runtime TO attacker;
SQL
if { echo BEGIN\;; cat 8i-database.sql; echo COMMIT\;; } | timeout 20s docker exec -i "$name" psql -X -v ON_ERROR_STOP=1 -U supabase_admin -d re8ch_billing >/dev/null 2>&1; then echo 'foreign membership accepted' >&2; exit 1; fi
echo 'PASS: PG18 nonsuper bootstrap, repeat, runtime DML, denied DDL/owner SET, creator admin-only, foreign-membership guard'

# Every attack starts without the transitional login grant, so rejected plans
# must not add any new runtime access. Objects use local synthetic fixtures only.
timeout 10s docker exec -i "$name" psql -X -v ON_ERROR_STOP=1 -U supabase_admin -d re8ch_billing >/dev/null <<'SQL'
REVOKE eighti_runtime FROM attacker;
REVOKE eighti_runtime FROM mcp_catalog_runtime;
SQL
reject_plan(){
 if { echo BEGIN\;; cat 8i-database.sql; echo COMMIT\;; } | timeout 20s docker exec -i "$name" psql -X -v ON_ERROR_STOP=1 -U supabase_admin -d re8ch_billing >/dev/null 2>&1; then echo "unsafe plan accepted: $1" >&2; exit 1; fi
 timeout 10s docker exec -i "$name" psql -X -v ON_ERROR_STOP=1 -U postgres -d re8ch_billing >/dev/null <<'SQL'
DO $$ BEGIN IF pg_has_role('mcp_catalog_runtime','eighti_runtime','MEMBER') THEN RAISE EXCEPTION 'failed plan added runtime login authority'; END IF; END $$;
SQL
}
fixture(){ timeout 10s docker exec -i "$name" psql -X -v ON_ERROR_STOP=1 -U postgres -d re8ch_billing >/dev/null; }
fixture <<'SQL'
CREATE TABLE public.private_billing(secret text);
GRANT SELECT ON public.private_billing TO eighti_runtime;
SQL
reject_plan external-table-grant
fixture <<'SQL'
REVOKE SELECT ON public.private_billing FROM eighti_runtime;
CREATE VIEW eighti.unreviewed_view AS SELECT 1 AS x;
ALTER VIEW eighti.unreviewed_view OWNER TO eighti_owner;
SQL
reject_plan unknown-owned-view
fixture <<'SQL'
DROP VIEW eighti.unreviewed_view;
CREATE FUNCTION eighti.unreviewed_function() RETURNS int LANGUAGE sql SECURITY DEFINER AS 'SELECT 1';
ALTER FUNCTION eighti.unreviewed_function() OWNER TO eighti_owner;
SQL
reject_plan unknown-definer-function
fixture <<'SQL'
DROP FUNCTION eighti.unreviewed_function();
ALTER DEFAULT PRIVILEGES FOR ROLE postgres IN SCHEMA public GRANT SELECT ON TABLES TO eighti_runtime;
SQL
reject_plan external-default-ACL
fixture <<'SQL'
ALTER DEFAULT PRIVILEGES FOR ROLE postgres IN SCHEMA public REVOKE SELECT ON TABLES FROM eighti_runtime;
CREATE TABLE public.foreign_owned(x int);
ALTER TABLE public.foreign_owned OWNER TO eighti_migrator;
SQL
reject_plan external-owned-object
echo 'PASS: external grant, unknown view/function, default ACL, foreign owner all rejected before new login inheritance'

# A wrong preexisting002 default must be rejected, not hidden by IF NOT EXISTS.
fixture <<'SQL'
DROP TABLE public.foreign_owned;
ALTER TABLE eighti.agent_sessions ALTER COLUMN reported_state SET DEFAULT 'offline';
SQL
if { echo BEGIN\;; cat 8i-presence.sql; echo COMMIT\;; } | timeout 20s docker exec -i "$name" psql -X -v ON_ERROR_STOP=1 -U supabase_admin -d re8ch_billing >/dev/null 2>&1; then echo 'drifted presence default accepted' >&2; exit 1; fi
fixture <<'SQL'
DO $$ BEGIN IF NOT EXISTS(SELECT FROM eighti.agent_sessions WHERE session_ref='pre-upgrade-fixture' AND display_name='preserve this row' AND reported_state='working') THEN RAISE EXCEPTION 'upgrade lost preexisting row'; END IF; END $$;
SQL
echo 'PASS: presence additive upgrade repeated, old row preserved, drifted default rejected'
