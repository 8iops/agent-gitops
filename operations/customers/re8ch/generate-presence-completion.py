#!/usr/bin/env python3
"""Render one reviewed 002 completion after 003; never replay legacy plans."""
import argparse
import hashlib
from pathlib import Path
HERE=Path(__file__).resolve().parent
OLD=['dynamic_skills','agent_sessions','operations','mutation_plans','collaboration_connections']
TABLES=OLD+['catalog_revisions','catalog_heads','catalog_audiences']
def render():
 names=','.join("'"+x+"'" for x in TABLES);old=','.join("'"+x+"'" for x in OLD)
 legacy=(HERE/'8i-presence.sql').read_text()
 assert old in legacy
 body=legacy.replace(old,names)
 for line in body.splitlines():
  if line.startswith(('REVOKE ALL ON SCHEMA eighti FROM PUBLIC;','GRANT USAGE ON SCHEMA eighti TO eighti_runtime;','GRANT SELECT,INSERT,UPDATE,DELETE ON eighti.','GRANT eighti_runtime TO mcp_catalog_runtime ')):
   body=body.replace(line+'\n','')
 body=body.replace("'eighti-re8ch-presence-v2'", "'eighti-re8ch-presence-completion-v2'")
 snapshot=' UNION ALL '.join(f"SELECT '{t}'::text AS name,md5(coalesce(jsonb_agg(to_jsonb(t)-'reported_state'-'status_started_at' ORDER BY (to_jsonb(t)-'reported_state'-'status_started_at')::text)::text,'[]')) AS rows_hash FROM eighti.{t} t" for t in TABLES)
 prefix=f"""
-- One-time completion for the accepted eight-table customer baseline.
SET LOCAL lock_timeout = '5s';
SET LOCAL statement_timeout = '30s';
SELECT pg_advisory_xact_lock(732846103);
DO $completion_baseline$
BEGIN
 IF current_database()<>'re8ch_billing' OR current_user NOT IN ('supabase_admin','postgres') THEN RAISE EXCEPTION 'wrong completion database or executor'; END IF;
 IF (SELECT count(*) FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace WHERE n.nspname='eighti' AND c.relkind='r' AND c.relname IN ({names}) AND pg_get_userbyid(c.relowner)='eighti_owner')<>8 THEN RAISE EXCEPTION 'exact eight-table product custody required'; END IF;
 IF (SELECT count(*) FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace WHERE n.nspname='eighti' AND c.relkind='r')<>8 THEN RAISE EXCEPTION 'foreign product table'; END IF;
 IF EXISTS(SELECT FROM pg_attribute WHERE attrelid='eighti.agent_sessions'::regclass AND attname IN ('reported_state','status_started_at') AND NOT attisdropped) THEN RAISE EXCEPTION 'presence already complete or partial: verify receipt, never replay'; END IF;
 IF NOT pg_has_role('mcp_catalog_runtime','eighti_runtime','MEMBER') THEN RAISE EXCEPTION 'existing runtime custody required'; END IF;
END $completion_baseline$;
CREATE TEMP TABLE _eighti_completion_custody ON COMMIT DROP AS
SELECT (SELECT nspacl::text FROM pg_namespace WHERE nspname='eighti') AS schema_acl,
 (SELECT jsonb_agg(jsonb_build_array(roleid,member,grantor,admin_option,inherit_option,set_option) ORDER BY roleid,member,grantor) FROM pg_auth_members WHERE roleid IN ('eighti_owner'::regrole,'eighti_migrator'::regrole,'eighti_runtime'::regrole) OR member IN ('eighti_owner'::regrole,'eighti_migrator'::regrole,'eighti_runtime'::regrole)) AS memberships;
CREATE TEMP TABLE _eighti_completion_security ON COMMIT DROP AS
SELECT c.oid,c.relowner,c.relacl::text AS acl,c.relrowsecurity,c.relforcerowsecurity FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace WHERE n.nspname='eighti' AND c.relkind='r';
CREATE TEMP TABLE _eighti_completion_rows(name text,rows_hash text) ON COMMIT DROP;
CREATE TEMP TABLE _eighti_completion_after(name text,rows_hash text) ON COMMIT DROP;
"""
 suffix=f"""
DO $completion_preservation$
BEGIN
 IF (SELECT schema_acl FROM _eighti_completion_custody) IS DISTINCT FROM (SELECT nspacl::text FROM pg_namespace WHERE nspname='eighti') OR (SELECT memberships FROM _eighti_completion_custody) IS DISTINCT FROM (SELECT jsonb_agg(jsonb_build_array(roleid,member,grantor,admin_option,inherit_option,set_option) ORDER BY roleid,member,grantor) FROM pg_auth_members WHERE roleid IN ('eighti_owner'::regrole,'eighti_migrator'::regrole,'eighti_runtime'::regrole) OR member IN ('eighti_owner'::regrole,'eighti_migrator'::regrole,'eighti_runtime'::regrole)) THEN RAISE EXCEPTION 'schema ACL or role custody changed'; END IF;
 IF EXISTS(SELECT FROM _eighti_completion_security s JOIN pg_class c ON c.oid=s.oid WHERE (c.relowner,c.relacl::text,c.relrowsecurity,c.relforcerowsecurity) IS DISTINCT FROM (s.relowner,s.acl,s.relrowsecurity,s.relforcerowsecurity)) THEN RAISE EXCEPTION 'table security changed'; END IF;
 IF EXISTS((SELECT * FROM _eighti_completion_rows EXCEPT ({snapshot})) UNION ALL (({snapshot}) EXCEPT SELECT * FROM _eighti_completion_rows)) THEN RAISE EXCEPTION 'product rows changed'; END IF;
END $completion_preservation$;
"""
 body=body.replace('SET LOCAL ROLE eighti_owner;\n','GRANT SELECT,INSERT ON _eighti_completion_rows,_eighti_completion_after TO eighti_owner;\nSET LOCAL ROLE eighti_owner;\nLOCK TABLE '+','.join('eighti.'+t for t in TABLES)+' IN SHARE MODE;\nINSERT INTO _eighti_completion_rows '+snapshot+';\n',1)
 body=body.replace('RESET ROLE;','INSERT INTO _eighti_completion_after '+snapshot+';\nRESET ROLE;',1)
 suffix=suffix.replace('('+snapshot+')','SELECT * FROM _eighti_completion_after')
 # Catalog OID lookup does not require executor USAGE on the product schema.
 # The owner role performs every data/DDL operation after the custody guard.
 sql=prefix.lstrip()+body+suffix
 return sql.replace("'eighti.agent_sessions'::regclass", "(SELECT c.oid FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace WHERE n.nspname='eighti' AND c.relname='agent_sessions' AND c.relkind='r')")
if __name__=='__main__':
 p=argparse.ArgumentParser(description=__doc__);p.add_argument('--check',action='store_true');a=p.parse_args();sql=render();target=HERE/'8i-presence-completion.sql'
 if a.check:
  if target.read_text()!=sql:raise SystemExit('presence completion plan drift')
 else:target.write_text(sql)
