-- One-time completion for the accepted eight-table customer baseline.
SET LOCAL lock_timeout = '5s';
SET LOCAL statement_timeout = '30s';
SELECT pg_advisory_xact_lock(732846103);
DO $completion_baseline$
BEGIN
 IF current_database()<>'re8ch_billing' OR current_user NOT IN ('supabase_admin','postgres') THEN RAISE EXCEPTION 'wrong completion database or executor'; END IF;
 IF (SELECT count(*) FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace WHERE n.nspname='eighti' AND c.relkind='r' AND c.relname IN ('dynamic_skills','agent_sessions','operations','mutation_plans','collaboration_connections','catalog_revisions','catalog_heads','catalog_audiences') AND pg_get_userbyid(c.relowner)='eighti_owner')<>8 THEN RAISE EXCEPTION 'exact eight-table product custody required'; END IF;
 IF (SELECT count(*) FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace WHERE n.nspname='eighti' AND c.relkind='r')<>8 THEN RAISE EXCEPTION 'foreign product table'; END IF;
 IF EXISTS(SELECT FROM pg_attribute WHERE attrelid=(SELECT c.oid FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace WHERE n.nspname='eighti' AND c.relname='agent_sessions' AND c.relkind='r') AND attname IN ('reported_state','status_started_at') AND NOT attisdropped) THEN RAISE EXCEPTION 'presence already complete or partial: verify receipt, never replay'; END IF;
 IF NOT pg_has_role('mcp_catalog_runtime','eighti_runtime','MEMBER') THEN RAISE EXCEPTION 'existing runtime custody required'; END IF;
END $completion_baseline$;
CREATE TEMP TABLE _eighti_completion_custody ON COMMIT DROP AS
SELECT (SELECT nspacl::text FROM pg_namespace WHERE nspname='eighti') AS schema_acl,
 (SELECT jsonb_agg(jsonb_build_array(roleid,member,grantor,admin_option,inherit_option,set_option) ORDER BY roleid,member,grantor) FROM pg_auth_members WHERE roleid IN ('eighti_owner'::regrole,'eighti_migrator'::regrole,'eighti_runtime'::regrole) OR member IN ('eighti_owner'::regrole,'eighti_migrator'::regrole,'eighti_runtime'::regrole)) AS memberships;
CREATE TEMP TABLE _eighti_completion_security ON COMMIT DROP AS
SELECT c.oid,c.relowner,c.relacl::text AS acl,c.relrowsecurity,c.relforcerowsecurity FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace WHERE n.nspname='eighti' AND c.relkind='r';
CREATE TEMP TABLE _eighti_completion_rows(name text,rows_hash text) ON COMMIT DROP;
CREATE TEMP TABLE _eighti_completion_after(name text,rows_hash text) ON COMMIT DROP;
-- Product migration SHA256: 8c8548f1cdd2994589bfacc1fb71e298bd0589dec8bd6daa4ba9477a4c38f76b

DO $presence_target$
BEGIN
 IF current_database()<>'re8ch_billing' OR current_user NOT IN ('supabase_admin','postgres') THEN RAISE EXCEPTION 'wrong presence migration authority'; END IF;
 IF NOT EXISTS(SELECT FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace WHERE n.nspname='eighti' AND c.relname='agent_sessions' AND c.relkind='r' AND c.relowner=to_regrole('eighti_owner')) THEN RAISE EXCEPTION 'product session table custody missing'; END IF;
END $presence_target$;
SET LOCAL createrole_self_grant = '';
SET LOCAL lock_timeout = '5s';
SET LOCAL statement_timeout = '30s';
SELECT pg_advisory_xact_lock(732846103);
DO $guard$
DECLARE item text; executor oid := current_user::regrole;
BEGIN
 IF current_database()<>'re8ch_billing' OR current_user NOT IN ('supabase_admin','postgres') THEN RAISE EXCEPTION 'unreviewed database/executor'; END IF;
 IF NOT EXISTS(SELECT FROM pg_roles WHERE rolname='mcp_catalog_runtime' AND rolcanlogin AND NOT (rolsuper OR rolcreatedb OR rolcreaterole OR rolreplication OR rolbypassrls)) THEN RAISE EXCEPTION 'unexpected transitional runtime identity'; END IF;
 FOREACH item IN ARRAY ARRAY['eighti_owner','eighti_migrator','eighti_runtime'] LOOP
  IF NOT EXISTS(SELECT FROM pg_roles WHERE rolname=item) THEN EXECUTE format('CREATE ROLE %I NOLOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOREPLICATION NOBYPASSRLS',item); END IF;
  IF EXISTS(SELECT FROM pg_roles WHERE rolname=item AND (rolcanlogin OR rolsuper OR rolcreatedb OR rolcreaterole OR rolreplication OR rolbypassrls)) THEN RAISE EXCEPTION 'elevated product role %',item; END IF;
 END LOOP;
 IF EXISTS(SELECT FROM pg_auth_members WHERE roleid IN ('eighti_owner'::regrole,'eighti_migrator'::regrole,'eighti_runtime'::regrole) AND NOT (
  (member=executor AND grantor=10 AND admin_option AND NOT inherit_option AND NOT set_option)
  OR (roleid='eighti_owner'::regrole AND member='eighti_migrator'::regrole AND grantor=executor AND NOT admin_option AND NOT inherit_option AND set_option)
  OR (roleid='eighti_runtime'::regrole AND member='mcp_catalog_runtime'::regrole AND grantor=executor AND NOT admin_option AND inherit_option AND NOT set_option)))
  OR EXISTS(SELECT FROM pg_auth_members WHERE member IN ('eighti_owner'::regrole,'eighti_migrator'::regrole,'eighti_runtime'::regrole) AND NOT(roleid='eighti_owner'::regrole AND member='eighti_migrator'::regrole)) THEN RAISE EXCEPTION 'unexpected product role membership'; END IF;
 IF EXISTS(SELECT FROM pg_namespace WHERE nspname='eighti' AND nspowner<>'eighti_owner'::regrole)
 OR EXISTS(SELECT FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace WHERE n.nspname='eighti' AND (c.relowner<>'eighti_owner'::regrole OR (c.relkind='r' AND c.relname NOT IN ('dynamic_skills','agent_sessions','operations','mutation_plans','collaboration_connections','catalog_revisions','catalog_heads','catalog_audiences')))) THEN RAISE EXCEPTION 'foreign product schema or relation'; END IF;
 IF pg_has_role('mcp_catalog_runtime','eighti_owner','MEMBER') OR pg_has_role('mcp_catalog_runtime','eighti_migrator','MEMBER')
 OR (to_regnamespace('eighti') IS NOT NULL AND has_schema_privilege('mcp_catalog_runtime',to_regnamespace('eighti'),'CREATE')) THEN RAISE EXCEPTION 'transitional login has migration authority'; END IF;
 -- Only exact product tables and their PostgreSQL-owned index/TOAST closure exist.
 IF EXISTS(SELECT FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace
   WHERE n.nspname='eighti' AND NOT (
    (c.relkind='r' AND c.relname IN ('dynamic_skills','agent_sessions','operations','mutation_plans','collaboration_connections','catalog_revisions','catalog_heads','catalog_audiences'))
    OR (c.relkind='i' AND EXISTS(SELECT FROM pg_index i JOIN pg_class t ON t.oid=i.indrelid WHERE i.indexrelid=c.oid AND t.relnamespace=n.oid AND t.relname IN ('dynamic_skills','agent_sessions','operations','mutation_plans','collaboration_connections','catalog_revisions','catalog_heads','catalog_audiences')))))
 OR EXISTS(SELECT FROM pg_proc p JOIN pg_namespace n ON n.oid=p.pronamespace WHERE n.nspname='eighti')
 OR EXISTS(SELECT FROM pg_type t JOIN pg_namespace n ON n.oid=t.typnamespace WHERE n.nspname='eighti' AND NOT (
   (t.typtype='c' AND EXISTS(SELECT FROM pg_class c WHERE c.oid=t.typrelid AND c.relnamespace=n.oid AND c.relkind='r' AND c.relname IN ('dynamic_skills','agent_sessions','operations','mutation_plans','collaboration_connections','catalog_revisions','catalog_heads','catalog_audiences')))
   OR (t.typelem<>0 AND EXISTS(SELECT FROM pg_type b JOIN pg_class c ON c.oid=b.typrelid WHERE b.oid=t.typelem AND b.typarray=t.oid AND c.relnamespace=n.oid AND c.relkind='r' AND c.relname IN ('dynamic_skills','agent_sessions','operations','mutation_plans','collaboration_connections','catalog_revisions','catalog_heads','catalog_audiences'))))) THEN RAISE EXCEPTION 'unknown product object'; END IF;
 IF EXISTS(SELECT FROM pg_class c WHERE c.relowner IN ('eighti_owner'::regrole,'eighti_migrator'::regrole,'eighti_runtime'::regrole) AND NOT (
  c.relowner='eighti_owner'::regrole AND (
   (c.relnamespace=to_regnamespace('eighti') AND c.relkind='r' AND c.relname IN ('dynamic_skills','agent_sessions','operations','mutation_plans','collaboration_connections','catalog_revisions','catalog_heads','catalog_audiences'))
   OR EXISTS(SELECT FROM pg_class t WHERE t.relnamespace=to_regnamespace('eighti') AND t.relkind='r' AND t.relname IN ('dynamic_skills','agent_sessions','operations','mutation_plans','collaboration_connections','catalog_revisions','catalog_heads','catalog_audiences') AND (
    c.oid=t.reltoastrelid OR EXISTS(SELECT FROM pg_index i WHERE i.indexrelid=c.oid AND i.indrelid IN (t.oid,t.reltoastrelid)))))))
 OR EXISTS(SELECT FROM pg_namespace WHERE nspowner IN ('eighti_owner'::regrole,'eighti_migrator'::regrole,'eighti_runtime'::regrole) AND NOT(nspname='eighti' AND nspowner='eighti_owner'::regrole))
 OR EXISTS(SELECT FROM pg_proc WHERE proowner IN ('eighti_owner'::regrole,'eighti_migrator'::regrole,'eighti_runtime'::regrole))
 OR EXISTS(SELECT FROM pg_database WHERE datdba IN ('eighti_owner'::regrole,'eighti_migrator'::regrole,'eighti_runtime'::regrole))
 OR EXISTS(SELECT FROM pg_class c CROSS JOIN LATERAL aclexplode(c.relacl) a WHERE a.grantee IN ('eighti_owner'::regrole,'eighti_migrator'::regrole,'eighti_runtime'::regrole) AND NOT (
  c.relnamespace=to_regnamespace('eighti') AND c.relkind='r' AND c.relname IN ('dynamic_skills','agent_sessions','operations','mutation_plans','collaboration_connections','catalog_revisions','catalog_heads','catalog_audiences') AND (
   a.grantee='eighti_owner'::regrole OR (a.grantee='eighti_runtime'::regrole AND a.privilege_type IN ('SELECT','INSERT','UPDATE','DELETE') AND NOT a.is_grantable))))
 OR EXISTS(SELECT FROM pg_namespace n CROSS JOIN LATERAL aclexplode(n.nspacl) a WHERE a.grantee IN ('eighti_owner'::regrole,'eighti_migrator'::regrole,'eighti_runtime'::regrole) AND NOT(n.nspname='eighti' AND (a.grantee='eighti_owner'::regrole OR (a.grantee='eighti_runtime'::regrole AND a.privilege_type='USAGE' AND NOT a.is_grantable))))
 OR EXISTS(SELECT FROM pg_proc p CROSS JOIN LATERAL aclexplode(p.proacl) a WHERE a.grantee IN ('eighti_owner'::regrole,'eighti_migrator'::regrole,'eighti_runtime'::regrole))
 OR EXISTS(SELECT FROM pg_attribute a CROSS JOIN LATERAL aclexplode(a.attacl) x WHERE x.grantee IN ('eighti_owner'::regrole,'eighti_migrator'::regrole,'eighti_runtime'::regrole))
 OR EXISTS(SELECT FROM pg_type t WHERE t.typowner IN ('eighti_owner'::regrole,'eighti_migrator'::regrole,'eighti_runtime'::regrole) AND NOT(t.typowner='eighti_owner'::regrole AND t.typnamespace=to_regnamespace('eighti') AND (t.typrelid<>0 OR t.typelem<>0)))
 OR EXISTS(SELECT FROM pg_default_acl d CROSS JOIN LATERAL aclexplode(d.defaclacl) a WHERE d.defaclrole IN ('eighti_owner'::regrole,'eighti_migrator'::regrole,'eighti_runtime'::regrole) OR a.grantee IN ('eighti_owner'::regrole,'eighti_migrator'::regrole,'eighti_runtime'::regrole))
 OR EXISTS(SELECT FROM pg_database d CROSS JOIN LATERAL aclexplode(d.datacl) a WHERE a.grantee IN ('eighti_owner'::regrole,'eighti_migrator'::regrole,'eighti_runtime'::regrole)) THEN RAISE EXCEPTION 'foreign role ownership or ACL'; END IF;
 GRANT eighti_owner TO eighti_migrator WITH ADMIN FALSE, INHERIT FALSE, SET TRUE GRANTED BY CURRENT_USER;
 IF NOT (SELECT rolsuper FROM pg_roles WHERE oid=executor) THEN GRANT eighti_owner TO CURRENT_USER WITH ADMIN FALSE, INHERIT TRUE, SET TRUE GRANTED BY CURRENT_USER; END IF;
 IF has_database_privilege('eighti_owner',current_database(),'CREATE') THEN RAISE EXCEPTION 'unexpected product database CREATE'; END IF;
 IF to_regnamespace('eighti') IS NULL THEN
  GRANT CREATE ON DATABASE re8ch_billing TO eighti_owner;
  CREATE SCHEMA eighti AUTHORIZATION eighti_owner;
  REVOKE CREATE ON DATABASE re8ch_billing FROM eighti_owner;
 END IF;
END $guard$;
GRANT SELECT,INSERT ON _eighti_completion_rows,_eighti_completion_after TO eighti_owner;
SET LOCAL ROLE eighti_owner;
LOCK TABLE eighti.dynamic_skills,eighti.agent_sessions,eighti.operations,eighti.mutation_plans,eighti.collaboration_connections,eighti.catalog_revisions,eighti.catalog_heads,eighti.catalog_audiences IN SHARE MODE;
INSERT INTO _eighti_completion_rows SELECT 'dynamic_skills'::text AS name,md5(coalesce(jsonb_agg(to_jsonb(t)-'reported_state'-'status_started_at' ORDER BY (to_jsonb(t)-'reported_state'-'status_started_at')::text)::text,'[]')) AS rows_hash FROM eighti.dynamic_skills t UNION ALL SELECT 'agent_sessions'::text AS name,md5(coalesce(jsonb_agg(to_jsonb(t)-'reported_state'-'status_started_at' ORDER BY (to_jsonb(t)-'reported_state'-'status_started_at')::text)::text,'[]')) AS rows_hash FROM eighti.agent_sessions t UNION ALL SELECT 'operations'::text AS name,md5(coalesce(jsonb_agg(to_jsonb(t)-'reported_state'-'status_started_at' ORDER BY (to_jsonb(t)-'reported_state'-'status_started_at')::text)::text,'[]')) AS rows_hash FROM eighti.operations t UNION ALL SELECT 'mutation_plans'::text AS name,md5(coalesce(jsonb_agg(to_jsonb(t)-'reported_state'-'status_started_at' ORDER BY (to_jsonb(t)-'reported_state'-'status_started_at')::text)::text,'[]')) AS rows_hash FROM eighti.mutation_plans t UNION ALL SELECT 'collaboration_connections'::text AS name,md5(coalesce(jsonb_agg(to_jsonb(t)-'reported_state'-'status_started_at' ORDER BY (to_jsonb(t)-'reported_state'-'status_started_at')::text)::text,'[]')) AS rows_hash FROM eighti.collaboration_connections t UNION ALL SELECT 'catalog_revisions'::text AS name,md5(coalesce(jsonb_agg(to_jsonb(t)-'reported_state'-'status_started_at' ORDER BY (to_jsonb(t)-'reported_state'-'status_started_at')::text)::text,'[]')) AS rows_hash FROM eighti.catalog_revisions t UNION ALL SELECT 'catalog_heads'::text AS name,md5(coalesce(jsonb_agg(to_jsonb(t)-'reported_state'-'status_started_at' ORDER BY (to_jsonb(t)-'reported_state'-'status_started_at')::text)::text,'[]')) AS rows_hash FROM eighti.catalog_heads t UNION ALL SELECT 'catalog_audiences'::text AS name,md5(coalesce(jsonb_agg(to_jsonb(t)-'reported_state'-'status_started_at' ORDER BY (to_jsonb(t)-'reported_state'-'status_started_at')::text)::text,'[]')) AS rows_hash FROM eighti.catalog_audiences t;

LOCK TABLE eighti.agent_sessions IN ACCESS EXCLUSIVE MODE;
CREATE TEMP TABLE _eighti_presence_snapshot ON COMMIT DROP AS
SELECT md5(coalesce(jsonb_agg(to_jsonb(s)-'reported_state'-'status_started_at' ORDER BY session_ref)::text,'[]')) AS rows_hash,
 (SELECT jsonb_build_array(relrowsecurity,relforcerowsecurity,relacl::text) FROM pg_class WHERE oid=(SELECT c.oid FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace WHERE n.nspname='eighti' AND c.relname='agent_sessions' AND c.relkind='r')) AS security
FROM eighti.agent_sessions s;
CREATE TEMP TABLE _eighti_presence_expected(reported_state TEXT NOT NULL DEFAULT 'working' CHECK(reported_state IN ('idle','working','waiting','degraded','offline')),status_started_at TIMESTAMPTZ NOT NULL DEFAULT now()) ON COMMIT DROP;
ALTER TABLE eighti.agent_sessions ADD COLUMN IF NOT EXISTS reported_state TEXT NOT NULL DEFAULT 'working' CHECK (reported_state IN ('idle','working','waiting','degraded','offline'));
ALTER TABLE eighti.agent_sessions ADD COLUMN IF NOT EXISTS status_started_at TIMESTAMPTZ NOT NULL DEFAULT now();

DO $presence_verify$
BEGIN
 IF (SELECT count(*) FROM pg_attribute WHERE attrelid=(SELECT c.oid FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace WHERE n.nspname='eighti' AND c.relname='agent_sessions' AND c.relkind='r') AND attname IN ('reported_state','status_started_at') AND attnotnull AND NOT attisdropped AND ((attname='reported_state' AND atttypid='text'::regtype) OR (attname='status_started_at' AND atttypid='timestamptz'::regtype)))<>2 THEN RAISE EXCEPTION 'presence columns drifted'; END IF;
 IF NOT EXISTS(SELECT FROM pg_constraint c WHERE c.conrelid=(SELECT c.oid FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace WHERE n.nspname='eighti' AND c.relname='agent_sessions' AND c.relkind='r') AND c.contype='c' AND c.convalidated AND pg_get_expr(c.conbin,c.conrelid)=(SELECT pg_get_expr(e.conbin,e.conrelid) FROM pg_constraint e WHERE e.conrelid='_eighti_presence_expected'::regclass AND e.contype='c')) THEN RAISE EXCEPTION 'presence state constraint drifted'; END IF;
 IF EXISTS(SELECT FROM pg_attribute a JOIN pg_attrdef d ON d.adrelid=a.attrelid AND d.adnum=a.attnum WHERE a.attrelid=(SELECT c.oid FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace WHERE n.nspname='eighti' AND c.relname='agent_sessions' AND c.relkind='r') AND a.attname IN ('reported_state','status_started_at') AND pg_get_expr(d.adbin,d.adrelid)<>(SELECT pg_get_expr(ed.adbin,ed.adrelid) FROM pg_attribute ea JOIN pg_attrdef ed ON ed.adrelid=ea.attrelid AND ed.adnum=ea.attnum WHERE ea.attrelid='_eighti_presence_expected'::regclass AND ea.attname=a.attname)) THEN RAISE EXCEPTION 'presence defaults drifted'; END IF;
 IF (SELECT count(*) FROM pg_attrdef d JOIN pg_attribute a ON a.attrelid=d.adrelid AND a.attnum=d.adnum WHERE a.attrelid=(SELECT c.oid FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace WHERE n.nspname='eighti' AND c.relname='agent_sessions' AND c.relkind='r') AND a.attname IN ('reported_state','status_started_at'))<>2 THEN RAISE EXCEPTION 'presence defaults missing'; END IF;
 IF (SELECT rows_hash FROM _eighti_presence_snapshot) IS DISTINCT FROM (SELECT md5(coalesce(jsonb_agg(to_jsonb(s)-'reported_state'-'status_started_at' ORDER BY session_ref)::text,'[]')) FROM eighti.agent_sessions s) OR (SELECT security FROM _eighti_presence_snapshot) IS DISTINCT FROM (SELECT jsonb_build_array(relrowsecurity,relforcerowsecurity,relacl::text) FROM pg_class WHERE oid=(SELECT c.oid FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace WHERE n.nspname='eighti' AND c.relname='agent_sessions' AND c.relkind='r')) THEN RAISE EXCEPTION 'presence data or security changed'; END IF;
END $presence_verify$;
INSERT INTO _eighti_completion_after SELECT 'dynamic_skills'::text AS name,md5(coalesce(jsonb_agg(to_jsonb(t)-'reported_state'-'status_started_at' ORDER BY (to_jsonb(t)-'reported_state'-'status_started_at')::text)::text,'[]')) AS rows_hash FROM eighti.dynamic_skills t UNION ALL SELECT 'agent_sessions'::text AS name,md5(coalesce(jsonb_agg(to_jsonb(t)-'reported_state'-'status_started_at' ORDER BY (to_jsonb(t)-'reported_state'-'status_started_at')::text)::text,'[]')) AS rows_hash FROM eighti.agent_sessions t UNION ALL SELECT 'operations'::text AS name,md5(coalesce(jsonb_agg(to_jsonb(t)-'reported_state'-'status_started_at' ORDER BY (to_jsonb(t)-'reported_state'-'status_started_at')::text)::text,'[]')) AS rows_hash FROM eighti.operations t UNION ALL SELECT 'mutation_plans'::text AS name,md5(coalesce(jsonb_agg(to_jsonb(t)-'reported_state'-'status_started_at' ORDER BY (to_jsonb(t)-'reported_state'-'status_started_at')::text)::text,'[]')) AS rows_hash FROM eighti.mutation_plans t UNION ALL SELECT 'collaboration_connections'::text AS name,md5(coalesce(jsonb_agg(to_jsonb(t)-'reported_state'-'status_started_at' ORDER BY (to_jsonb(t)-'reported_state'-'status_started_at')::text)::text,'[]')) AS rows_hash FROM eighti.collaboration_connections t UNION ALL SELECT 'catalog_revisions'::text AS name,md5(coalesce(jsonb_agg(to_jsonb(t)-'reported_state'-'status_started_at' ORDER BY (to_jsonb(t)-'reported_state'-'status_started_at')::text)::text,'[]')) AS rows_hash FROM eighti.catalog_revisions t UNION ALL SELECT 'catalog_heads'::text AS name,md5(coalesce(jsonb_agg(to_jsonb(t)-'reported_state'-'status_started_at' ORDER BY (to_jsonb(t)-'reported_state'-'status_started_at')::text)::text,'[]')) AS rows_hash FROM eighti.catalog_heads t UNION ALL SELECT 'catalog_audiences'::text AS name,md5(coalesce(jsonb_agg(to_jsonb(t)-'reported_state'-'status_started_at' ORDER BY (to_jsonb(t)-'reported_state'-'status_started_at')::text)::text,'[]')) AS rows_hash FROM eighti.catalog_audiences t;
RESET ROLE;
DO $finish$
BEGIN
 IF NOT (SELECT rolsuper FROM pg_roles WHERE rolname=current_user) THEN REVOKE eighti_owner FROM CURRENT_USER GRANTED BY CURRENT_USER RESTRICT; END IF;
 IF EXISTS(SELECT FROM pg_auth_members WHERE roleid='eighti_owner'::regrole AND member=current_user::regrole AND grantor=current_user::regrole) THEN RAISE EXCEPTION 'temporary owner authority survived'; END IF;
END $finish$;
SELECT 'eighti-re8ch-presence-completion-v2' AS migration, '8iops/agent-gitops' AS source_authority, 'customer-transitional-catalog-login' AS credential_profile;

DO $completion_preservation$
BEGIN
 IF (SELECT schema_acl FROM _eighti_completion_custody) IS DISTINCT FROM (SELECT nspacl::text FROM pg_namespace WHERE nspname='eighti') OR (SELECT memberships FROM _eighti_completion_custody) IS DISTINCT FROM (SELECT jsonb_agg(jsonb_build_array(roleid,member,grantor,admin_option,inherit_option,set_option) ORDER BY roleid,member,grantor) FROM pg_auth_members WHERE roleid IN ('eighti_owner'::regrole,'eighti_migrator'::regrole,'eighti_runtime'::regrole) OR member IN ('eighti_owner'::regrole,'eighti_migrator'::regrole,'eighti_runtime'::regrole)) THEN RAISE EXCEPTION 'schema ACL or role custody changed'; END IF;
 IF EXISTS(SELECT FROM _eighti_completion_security s JOIN pg_class c ON c.oid=s.oid WHERE (c.relowner,c.relacl::text,c.relrowsecurity,c.relforcerowsecurity) IS DISTINCT FROM (s.relowner,s.acl,s.relrowsecurity,s.relforcerowsecurity)) THEN RAISE EXCEPTION 'table security changed'; END IF;
 IF EXISTS((SELECT * FROM _eighti_completion_rows EXCEPT SELECT * FROM _eighti_completion_after) UNION ALL (SELECT * FROM _eighti_completion_after EXCEPT SELECT * FROM _eighti_completion_rows)) THEN RAISE EXCEPTION 'product rows changed'; END IF;
END $completion_preservation$;
