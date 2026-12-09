#!/usr/bin/env python3
"""Generate a bounded customer migration; no DB/network/credential access."""
from pathlib import Path
import hashlib, sys
here=Path(__file__).resolve().parent
root=here.parents[2]
raw=(root/'runtime/8i/migrations/002_presence.sql').read_bytes()
lines=raw.decode().splitlines()
assert lines.count('BEGIN;')==lines.count('COMMIT;')==1
body='\n'.join(x for x in lines if x not in ('BEGIN;','COMMIT;') and not x.startswith('--'))+'\n'
pre="""
DO $presence_target$
BEGIN
 IF current_database()<>'re8ch_billing' OR current_user NOT IN ('supabase_admin','postgres') THEN RAISE EXCEPTION 'wrong presence migration authority'; END IF;
 IF NOT EXISTS(SELECT FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace WHERE n.nspname='eighti' AND c.relname='agent_sessions' AND c.relkind='r' AND c.relowner=to_regrole('eighti_owner')) THEN RAISE EXCEPTION 'product session table custody missing'; END IF;
END $presence_target$;
"""
snapshot="""
LOCK TABLE eighti.agent_sessions IN ACCESS EXCLUSIVE MODE;
CREATE TEMP TABLE _eighti_presence_snapshot ON COMMIT DROP AS
SELECT md5(coalesce(jsonb_agg(to_jsonb(s)-'reported_state'-'status_started_at' ORDER BY session_ref)::text,'[]')) AS rows_hash,
 (SELECT jsonb_build_array(relrowsecurity,relforcerowsecurity,relacl::text) FROM pg_class WHERE oid='eighti.agent_sessions'::regclass) AS security
FROM eighti.agent_sessions s;
CREATE TEMP TABLE _eighti_presence_expected(reported_state TEXT NOT NULL DEFAULT 'working' CHECK(reported_state IN ('idle','working','waiting','degraded','offline')),status_started_at TIMESTAMPTZ NOT NULL DEFAULT now()) ON COMMIT DROP;
"""
post="""
DO $presence_verify$
BEGIN
 IF (SELECT count(*) FROM pg_attribute WHERE attrelid='eighti.agent_sessions'::regclass AND attname IN ('reported_state','status_started_at') AND attnotnull AND NOT attisdropped AND ((attname='reported_state' AND atttypid='text'::regtype) OR (attname='status_started_at' AND atttypid='timestamptz'::regtype)))<>2 THEN RAISE EXCEPTION 'presence columns drifted'; END IF;
 IF NOT EXISTS(SELECT FROM pg_constraint c WHERE c.conrelid='eighti.agent_sessions'::regclass AND c.contype='c' AND c.convalidated AND pg_get_expr(c.conbin,c.conrelid)=(SELECT pg_get_expr(e.conbin,e.conrelid) FROM pg_constraint e WHERE e.conrelid='_eighti_presence_expected'::regclass AND e.contype='c')) THEN RAISE EXCEPTION 'presence state constraint drifted'; END IF;
 IF EXISTS(SELECT FROM pg_attribute a JOIN pg_attrdef d ON d.adrelid=a.attrelid AND d.adnum=a.attnum WHERE a.attrelid='eighti.agent_sessions'::regclass AND a.attname IN ('reported_state','status_started_at') AND pg_get_expr(d.adbin,d.adrelid)<>(SELECT pg_get_expr(ed.adbin,ed.adrelid) FROM pg_attribute ea JOIN pg_attrdef ed ON ed.adrelid=ea.attrelid AND ed.adnum=ea.attnum WHERE ea.attrelid='_eighti_presence_expected'::regclass AND ea.attname=a.attname)) THEN RAISE EXCEPTION 'presence defaults drifted'; END IF;
 IF (SELECT count(*) FROM pg_attrdef d JOIN pg_attribute a ON a.attrelid=d.adrelid AND a.attnum=d.adnum WHERE a.attrelid='eighti.agent_sessions'::regclass AND a.attname IN ('reported_state','status_started_at'))<>2 THEN RAISE EXCEPTION 'presence defaults missing'; END IF;
 IF (SELECT rows_hash FROM _eighti_presence_snapshot) IS DISTINCT FROM (SELECT md5(coalesce(jsonb_agg(to_jsonb(s)-'reported_state'-'status_started_at' ORDER BY session_ref)::text,'[]')) FROM eighti.agent_sessions s) OR (SELECT security FROM _eighti_presence_snapshot) IS DISTINCT FROM (SELECT jsonb_build_array(relrowsecurity,relforcerowsecurity,relacl::text) FROM pg_class WHERE oid='eighti.agent_sessions'::regclass) THEN RAISE EXCEPTION 'presence data or security changed'; END IF;
END $presence_verify$;
"""
out='-- Product migration SHA256: '+hashlib.sha256(raw).hexdigest()+'\n'+pre+(here/'roles-before.sql').read_text()+snapshot+body+post+(here/'roles-after.sql').read_text()
out=out.replace("'eighti-re8ch-database-v1' AS migration","'eighti-re8ch-presence-v2' AS migration")
path=here/'8i-presence.sql'
if '--check' in sys.argv:
 assert path.read_text()==out,'presence plan drift'
else:path.write_text(out)
