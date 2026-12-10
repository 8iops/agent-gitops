#!/usr/bin/env python3
"""Generate the one-time, additive customer Catalog migration; no DB access."""
import argparse
import hashlib
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
OLD = ['dynamic_skills', 'agent_sessions', 'operations', 'mutation_plans', 'collaboration_connections']
NEW = ['catalog_revisions', 'catalog_heads', 'catalog_audiences']

def render():
    raw = (ROOT / 'runtime/8i/migrations/003_catalog.sql').read_bytes()
    lines = raw.decode().splitlines()
    assert lines.count('BEGIN;') == lines.count('COMMIT;') == 1
    body = '\n'.join(x for x in lines if x not in ('BEGIN;', 'COMMIT;')) + '\n'
    names = ','.join("'" + x + "'" for x in OLD)
    pre = f"""
SET LOCAL lock_timeout = '5s';
SET LOCAL statement_timeout = '30s';
SELECT pg_advisory_xact_lock(732846103);
DO $catalog_baseline$
BEGIN
 IF current_database()<>'re8ch_billing' OR current_user NOT IN ('supabase_admin','postgres') THEN RAISE EXCEPTION 'wrong Catalog migration authority'; END IF;
 IF (SELECT count(*) FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace WHERE n.nspname='eighti' AND c.relkind='r' AND c.relname IN ({names}) AND pg_get_userbyid(c.relowner)='eighti_owner')<>5 THEN RAISE EXCEPTION 'five-table product baseline required'; END IF;
 IF EXISTS(SELECT FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace WHERE n.nspname='eighti' AND c.relname IN ('catalog_revisions','catalog_heads','catalog_audiences')) THEN RAISE EXCEPTION 'Catalog already exists or is partial: verify receipt, never replay this one-time plan'; END IF;
 IF NOT has_schema_privilege('eighti_runtime','eighti','USAGE') OR NOT pg_has_role('mcp_catalog_runtime','eighti_runtime','MEMBER') THEN RAISE EXCEPTION 'existing runtime custody required'; END IF;
END $catalog_baseline$;
CREATE TEMP TABLE _eighti_catalog_custody ON COMMIT DROP AS
SELECT (SELECT nspacl::text FROM pg_namespace WHERE nspname='eighti') AS schema_acl,
 (SELECT jsonb_agg(jsonb_build_array(roleid,member,grantor,admin_option,inherit_option,set_option) ORDER BY roleid,member,grantor) FROM pg_auth_members WHERE roleid IN ('eighti_owner'::regrole,'eighti_migrator'::regrole,'eighti_runtime'::regrole) OR member IN ('eighti_owner'::regrole,'eighti_migrator'::regrole,'eighti_runtime'::regrole)) AS memberships;
"""
    snapshot = f"""CREATE TEMP TABLE _eighti_catalog_security ON COMMIT DROP AS
SELECT c.oid,c.relowner,c.relacl::text AS acl,c.relrowsecurity,c.relforcerowsecurity
FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace WHERE n.nspname='eighti' AND c.relname IN ({names});
GRANT SELECT ON _eighti_catalog_security TO eighti_owner;
SET LOCAL ROLE eighti_owner;
"""
    snapshot += "LOCK TABLE " + ','.join('eighti.' + x for x in OLD) + " IN SHARE MODE;\n"
    grant = 'GRANT SELECT,INSERT,UPDATE,DELETE ON ' + ','.join('eighti.' + x for x in NEW) + ' TO eighti_runtime;\n'
    # Existing bootstrap guard is deliberately evaluated BEFORE new relations exist.
    # Its legacy SQL bytes and role allowlist are never broadened for migration 003.
    cleanup = (HERE / 'roles-after.sql').read_text().replace("SELECT 'eighti-re8ch-database-v1' AS migration", "SELECT 'eighti-re8ch-catalog-v3' AS migration")
    verify = """
DO $catalog_preservation$
BEGIN
 IF (SELECT schema_acl FROM _eighti_catalog_custody) IS DISTINCT FROM (SELECT nspacl::text FROM pg_namespace WHERE nspname='eighti') OR (SELECT memberships FROM _eighti_catalog_custody) IS DISTINCT FROM (SELECT jsonb_agg(jsonb_build_array(roleid,member,grantor,admin_option,inherit_option,set_option) ORDER BY roleid,member,grantor) FROM pg_auth_members WHERE roleid IN ('eighti_owner'::regrole,'eighti_migrator'::regrole,'eighti_runtime'::regrole) OR member IN ('eighti_owner'::regrole,'eighti_migrator'::regrole,'eighti_runtime'::regrole)) THEN RAISE EXCEPTION 'legacy schema ACL or role custody changed'; END IF;
 IF EXISTS(SELECT FROM _eighti_catalog_security s JOIN pg_class c ON c.oid=s.oid WHERE (c.relowner,c.relacl::text,c.relrowsecurity,c.relforcerowsecurity) IS DISTINCT FROM (s.relowner,s.acl,s.relrowsecurity,s.relforcerowsecurity)) THEN RAISE EXCEPTION 'legacy product custody changed'; END IF;
 IF (SELECT count(*) FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace WHERE n.nspname='eighti' AND c.relname IN ('catalog_revisions','catalog_heads','catalog_audiences') AND c.relkind='r' AND pg_get_userbyid(c.relowner)='eighti_owner' AND NOT c.relrowsecurity AND NOT c.relforcerowsecurity)<>3 THEN RAISE EXCEPTION 'Catalog ownership differs'; END IF;
 IF has_schema_privilege('mcp_catalog_runtime','eighti','CREATE') OR pg_has_role('mcp_catalog_runtime','eighti_owner','MEMBER') OR pg_has_role('mcp_catalog_runtime','eighti_migrator','MEMBER') THEN RAISE EXCEPTION 'runtime gained migration authority'; END IF;
END $catalog_preservation$;
"""
    guard = (HERE / 'roles-before.sql').read_text()
    assert guard.endswith('SET LOCAL ROLE eighti_owner;\n')
    guard = guard.removesuffix('SET LOCAL ROLE eighti_owner;\n')
    return '-- Canonical 003 SHA256: ' + hashlib.sha256(raw).hexdigest() + '\n' + pre + guard + snapshot + body + grant + cleanup + verify

def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--check', action='store_true')
    parser.add_argument('--expected-sql-sha256')
    args = parser.parse_args()
    sql = render()
    path = HERE / '8i-catalog.sql'
    if args.expected_sql_sha256:
        if hashlib.sha256(sql.encode()).hexdigest() != args.expected_sql_sha256:
            raise SystemExit('reviewed Catalog SQL hash differs')
        print(sql, end='')
    elif args.check:
        if path.read_text() != sql:
            raise SystemExit('Catalog migration plan drift')
    else:
        path.write_text(sql)

if __name__ == '__main__':
    main()
