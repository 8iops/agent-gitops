-- Generated customer bootstrap; execute through governance API in ONE transaction.
-- Product DDL SHA256: 43e8f58640ac96b16c312df2353e512fbffc9f9a0a15f35a860cf4734e8c3dd8
SET LOCAL createrole_self_grant = '';
SET LOCAL lock_timeout = '5s';
SET LOCAL statement_timeout = '30s';
SELECT pg_advisory_xact_lock(732846103);
DO $guard$
DECLARE item text; executor oid := current_user::regrole;
BEGIN
 IF current_database()<>'re8ch_billing' OR current_user NOT IN ('supabase_admin','postgres') THEN RAISE EXCEPTION 'unreviewed database/executor'; END IF;
 IF NOT EXISTS(SELECT FROM pg_roles WHERE rolname='mcp_catalog_runtime' AND rolcanlogin AND rolinherit AND NOT (rolsuper OR rolcreatedb OR rolcreaterole OR rolreplication OR rolbypassrls)) THEN RAISE EXCEPTION 'unexpected transitional runtime identity'; END IF;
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
 OR EXISTS(SELECT FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace WHERE n.nspname='eighti' AND (c.relowner<>'eighti_owner'::regrole OR (c.relkind='r' AND c.relname NOT IN ('dynamic_skills','agent_sessions','operations','mutation_plans','collaboration_connections')))) THEN RAISE EXCEPTION 'foreign product schema or relation'; END IF;
 IF pg_has_role('mcp_catalog_runtime','eighti_owner','MEMBER') OR pg_has_role('mcp_catalog_runtime','eighti_migrator','MEMBER')
 OR (to_regnamespace('eighti') IS NOT NULL AND has_schema_privilege('mcp_catalog_runtime',to_regnamespace('eighti'),'CREATE')) THEN RAISE EXCEPTION 'transitional login has migration authority'; END IF;
 -- Only exact product tables and their PostgreSQL-owned index/TOAST closure exist.
 IF EXISTS(SELECT FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace
   WHERE n.nspname='eighti' AND NOT (
    (c.relkind='r' AND c.relname IN ('dynamic_skills','agent_sessions','operations','mutation_plans','collaboration_connections'))
    OR (c.relkind='i' AND EXISTS(SELECT FROM pg_index i JOIN pg_class t ON t.oid=i.indrelid WHERE i.indexrelid=c.oid AND t.relnamespace=n.oid AND t.relname IN ('dynamic_skills','agent_sessions','operations','mutation_plans','collaboration_connections')))))
 OR EXISTS(SELECT FROM pg_proc p JOIN pg_namespace n ON n.oid=p.pronamespace WHERE n.nspname='eighti')
 OR EXISTS(SELECT FROM pg_type t JOIN pg_namespace n ON n.oid=t.typnamespace WHERE n.nspname='eighti' AND NOT (
   (t.typtype='c' AND EXISTS(SELECT FROM pg_class c WHERE c.oid=t.typrelid AND c.relnamespace=n.oid AND c.relkind='r' AND c.relname IN ('dynamic_skills','agent_sessions','operations','mutation_plans','collaboration_connections')))
   OR (t.typelem<>0 AND EXISTS(SELECT FROM pg_type b JOIN pg_class c ON c.oid=b.typrelid WHERE b.oid=t.typelem AND b.typarray=t.oid AND c.relnamespace=n.oid AND c.relkind='r' AND c.relname IN ('dynamic_skills','agent_sessions','operations','mutation_plans','collaboration_connections'))))) THEN RAISE EXCEPTION 'unknown product object'; END IF;
 IF EXISTS(SELECT FROM pg_class c WHERE c.relowner IN ('eighti_owner'::regrole,'eighti_migrator'::regrole,'eighti_runtime'::regrole) AND NOT (
  c.relowner='eighti_owner'::regrole AND (
   (c.relnamespace=to_regnamespace('eighti') AND c.relkind='r' AND c.relname IN ('dynamic_skills','agent_sessions','operations','mutation_plans','collaboration_connections'))
   OR EXISTS(SELECT FROM pg_class t WHERE t.relnamespace=to_regnamespace('eighti') AND t.relkind='r' AND t.relname IN ('dynamic_skills','agent_sessions','operations','mutation_plans','collaboration_connections') AND (
    c.oid=t.reltoastrelid OR EXISTS(SELECT FROM pg_index i WHERE i.indexrelid=c.oid AND i.indrelid IN (t.oid,t.reltoastrelid)))))))
 OR EXISTS(SELECT FROM pg_namespace WHERE nspowner IN ('eighti_owner'::regrole,'eighti_migrator'::regrole,'eighti_runtime'::regrole) AND NOT(nspname='eighti' AND nspowner='eighti_owner'::regrole))
 OR EXISTS(SELECT FROM pg_proc WHERE proowner IN ('eighti_owner'::regrole,'eighti_migrator'::regrole,'eighti_runtime'::regrole))
 OR EXISTS(SELECT FROM pg_database WHERE datdba IN ('eighti_owner'::regrole,'eighti_migrator'::regrole,'eighti_runtime'::regrole))
 OR EXISTS(SELECT FROM pg_class c CROSS JOIN LATERAL aclexplode(c.relacl) a WHERE a.grantee IN ('eighti_owner'::regrole,'eighti_migrator'::regrole,'eighti_runtime'::regrole) AND NOT (
  c.relnamespace=to_regnamespace('eighti') AND c.relkind='r' AND c.relname IN ('dynamic_skills','agent_sessions','operations','mutation_plans','collaboration_connections') AND (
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
SET LOCAL ROLE eighti_owner;
CREATE TABLE IF NOT EXISTS eighti.dynamic_skills (
 ref TEXT PRIMARY KEY, tenant TEXT NOT NULL, name TEXT NOT NULL,
 version INTEGER NOT NULL, description TEXT NOT NULL, workflow TEXT NOT NULL,
 status TEXT NOT NULL CHECK(status IN ('Pending','Published','Revoked')),
 subject TEXT NOT NULL, reviewer TEXT, created_at TEXT NOT NULL, reviewed_at TEXT,
 owner_subject TEXT NOT NULL DEFAULT '', UNIQUE(tenant,name,version));
CREATE INDEX IF NOT EXISTS dynamic_skills_visible ON eighti.dynamic_skills(tenant,status,name,version);
CREATE TABLE IF NOT EXISTS eighti.agent_sessions (
 session_ref TEXT PRIMARY KEY, tenant TEXT NOT NULL, subject TEXT NOT NULL,
 display_name TEXT NOT NULL, activity_category TEXT NOT NULL,
 heartbeat_at TIMESTAMPTZ NOT NULL DEFAULT now(), expires_at TIMESTAMPTZ NOT NULL);
CREATE INDEX IF NOT EXISTS agent_sessions_visible ON eighti.agent_sessions(tenant,expires_at);
CREATE TABLE IF NOT EXISTS eighti.operations (
 operation_id TEXT PRIMARY KEY,tenant TEXT NOT NULL,subject TEXT NOT NULL,
 method TEXT NOT NULL,path TEXT NOT NULL,state TEXT NOT NULL CHECK(state IN ('Pending','Completed','Rejected','Unknown')),
 status INTEGER,response JSONB,created_at TIMESTAMPTZ NOT NULL DEFAULT now(),finished_at TIMESTAMPTZ);
CREATE TABLE IF NOT EXISTS eighti.mutation_plans (
 hash TEXT PRIMARY KEY,tenant TEXT NOT NULL,subject TEXT NOT NULL,
 expires_at TIMESTAMPTZ NOT NULL,plan JSONB NOT NULL,state TEXT NOT NULL,
 idempotency_key TEXT,result JSONB,updated_at TIMESTAMPTZ NOT NULL DEFAULT now(),
 UNIQUE(tenant,subject,idempotency_key));
CREATE TABLE IF NOT EXISTS eighti.collaboration_connections (
 ref TEXT PRIMARY KEY,tenant TEXT NOT NULL,subject TEXT NOT NULL,
 provider_credential_ref TEXT NOT NULL,scopes JSONB NOT NULL,state TEXT NOT NULL CHECK(state IN ('Ready','Revoked','ReauthorizationRequired')),
 account_id TEXT NOT NULL,expires_at TIMESTAMPTZ NOT NULL,created_at TIMESTAMPTZ NOT NULL DEFAULT now());
CREATE INDEX IF NOT EXISTS collaboration_owner ON eighti.collaboration_connections(tenant,subject);
REVOKE ALL ON SCHEMA eighti FROM PUBLIC;
GRANT USAGE ON SCHEMA eighti TO eighti_runtime;
GRANT SELECT,INSERT,UPDATE,DELETE ON eighti.dynamic_skills,eighti.agent_sessions,eighti.operations,eighti.mutation_plans,eighti.collaboration_connections TO eighti_runtime;
RESET ROLE;
GRANT eighti_runtime TO mcp_catalog_runtime WITH ADMIN FALSE, INHERIT TRUE, SET FALSE GRANTED BY CURRENT_USER;
DO $finish$
BEGIN
 IF NOT (SELECT rolsuper FROM pg_roles WHERE rolname=current_user) THEN REVOKE eighti_owner FROM CURRENT_USER GRANTED BY CURRENT_USER RESTRICT; END IF;
 IF EXISTS(SELECT FROM pg_auth_members WHERE roleid='eighti_owner'::regrole AND member=current_user::regrole AND grantor=current_user::regrole) THEN RAISE EXCEPTION 'temporary owner authority survived'; END IF;
END $finish$;
SELECT 'eighti-re8ch-database-v1' AS migration, '8iops/agent-gitops' AS source_authority, 'customer-transitional-catalog-login' AS credential_profile;
