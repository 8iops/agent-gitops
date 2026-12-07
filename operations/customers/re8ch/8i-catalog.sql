-- Canonical 003 SHA256: 52b2ade57b6a363512379f077f6abc2591bdbff5680df58fdc6928b2580c03a2

SET LOCAL lock_timeout = '5s';
SET LOCAL statement_timeout = '30s';
SELECT pg_advisory_xact_lock(732846103);
DO $catalog_baseline$
BEGIN
 IF current_database()<>'re8ch_billing' OR current_user NOT IN ('supabase_admin','postgres') THEN RAISE EXCEPTION 'wrong Catalog migration authority'; END IF;
 IF (SELECT count(*) FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace WHERE n.nspname='eighti' AND c.relkind='r' AND c.relname IN ('dynamic_skills','agent_sessions','operations','mutation_plans','collaboration_connections') AND pg_get_userbyid(c.relowner)='eighti_owner')<>5 THEN RAISE EXCEPTION 'five-table product baseline required'; END IF;
 IF EXISTS(SELECT FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace WHERE n.nspname='eighti' AND c.relname IN ('catalog_revisions','catalog_heads','catalog_audiences')) THEN RAISE EXCEPTION 'Catalog already exists or is partial: verify receipt, never replay this one-time plan'; END IF;
 IF NOT has_schema_privilege('eighti_runtime','eighti','USAGE') OR NOT pg_has_role('mcp_catalog_runtime','eighti_runtime','MEMBER') THEN RAISE EXCEPTION 'existing runtime custody required'; END IF;
END $catalog_baseline$;
CREATE TEMP TABLE _eighti_catalog_custody ON COMMIT DROP AS
SELECT (SELECT nspacl::text FROM pg_namespace WHERE nspname='eighti') AS schema_acl,
 (SELECT jsonb_agg(jsonb_build_array(roleid,member,grantor,admin_option,inherit_option,set_option) ORDER BY roleid,member,grantor) FROM pg_auth_members WHERE roleid IN ('eighti_owner'::regrole,'eighti_migrator'::regrole,'eighti_runtime'::regrole) OR member IN ('eighti_owner'::regrole,'eighti_migrator'::regrole,'eighti_runtime'::regrole)) AS memberships;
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
CREATE TEMP TABLE _eighti_catalog_security ON COMMIT DROP AS
SELECT c.oid,c.relowner,c.relacl::text AS acl,c.relrowsecurity,c.relforcerowsecurity
FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace WHERE n.nspname='eighti' AND c.relname IN ('dynamic_skills','agent_sessions','operations','mutation_plans','collaboration_connections');
GRANT SELECT ON _eighti_catalog_security TO eighti_owner;
SET LOCAL ROLE eighti_owner;
LOCK TABLE eighti.dynamic_skills,eighti.agent_sessions,eighti.operations,eighti.mutation_plans,eighti.collaboration_connections IN SHARE MODE;
-- Product-owned Catalog. Apply with migration authority before runtime upgrade.
CREATE TABLE IF NOT EXISTS eighti.catalog_revisions (
 owner_org TEXT NOT NULL CHECK(owner_org ~ '^[a-z0-9][a-z0-9_-]{0,127}$'),server_ref TEXT NOT NULL CHECK(server_ref ~ '^[a-z][a-z0-9-]{1,63}$'),revision_ref TEXT NOT NULL CHECK(revision_ref ~ '^rev_[a-f0-9]{64}$'),
 definition JSONB NOT NULL CHECK(jsonb_typeof(definition)='object'),tools JSONB NOT NULL CHECK(jsonb_typeof(tools)='array' AND jsonb_array_length(tools) BETWEEN 1 AND 64),created_by TEXT NOT NULL CHECK(length(created_by)>0),
 revoked BOOLEAN NOT NULL DEFAULT false,created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
 PRIMARY KEY(owner_org,server_ref,revision_ref));
CREATE TABLE IF NOT EXISTS eighti.catalog_heads (
 owner_org TEXT NOT NULL,server_ref TEXT NOT NULL,revision_ref TEXT,
 sequence BIGINT NOT NULL DEFAULT 0 CHECK(sequence BETWEEN 0 AND 9007199254740991),active BOOLEAN NOT NULL DEFAULT false,
 CHECK(NOT active OR revision_ref IS NOT NULL),
 PRIMARY KEY(owner_org,server_ref),
 FOREIGN KEY(owner_org,server_ref,revision_ref) REFERENCES eighti.catalog_revisions(owner_org,server_ref,revision_ref));
CREATE TABLE IF NOT EXISTS eighti.catalog_audiences (
 owner_org TEXT NOT NULL,server_ref TEXT NOT NULL,revision_ref TEXT NOT NULL,audience_org TEXT NOT NULL,
 PRIMARY KEY(owner_org,server_ref,revision_ref,audience_org),
 FOREIGN KEY(owner_org,server_ref,revision_ref) REFERENCES eighti.catalog_revisions(owner_org,server_ref,revision_ref));
GRANT SELECT,INSERT,UPDATE,DELETE ON eighti.catalog_revisions,eighti.catalog_heads,eighti.catalog_audiences TO eighti_runtime;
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
SELECT 'eighti-re8ch-catalog-v3' AS migration, '8iops/agent-gitops' AS source_authority, 'customer-transitional-catalog-login' AS credential_profile;

DO $catalog_preservation$
BEGIN
 IF (SELECT schema_acl FROM _eighti_catalog_custody) IS DISTINCT FROM (SELECT nspacl::text FROM pg_namespace WHERE nspname='eighti') OR (SELECT memberships FROM _eighti_catalog_custody) IS DISTINCT FROM (SELECT jsonb_agg(jsonb_build_array(roleid,member,grantor,admin_option,inherit_option,set_option) ORDER BY roleid,member,grantor) FROM pg_auth_members WHERE roleid IN ('eighti_owner'::regrole,'eighti_migrator'::regrole,'eighti_runtime'::regrole) OR member IN ('eighti_owner'::regrole,'eighti_migrator'::regrole,'eighti_runtime'::regrole)) THEN RAISE EXCEPTION 'legacy schema ACL or role custody changed'; END IF;
 IF EXISTS(SELECT FROM _eighti_catalog_security s JOIN pg_class c ON c.oid=s.oid WHERE (c.relowner,c.relacl::text,c.relrowsecurity,c.relforcerowsecurity) IS DISTINCT FROM (s.relowner,s.acl,s.relrowsecurity,s.relforcerowsecurity)) THEN RAISE EXCEPTION 'legacy product custody changed'; END IF;
 IF (SELECT count(*) FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace WHERE n.nspname='eighti' AND c.relname IN ('catalog_revisions','catalog_heads','catalog_audiences') AND c.relkind='r' AND pg_get_userbyid(c.relowner)='eighti_owner' AND NOT c.relrowsecurity AND NOT c.relforcerowsecurity)<>3 THEN RAISE EXCEPTION 'Catalog ownership differs'; END IF;
 IF has_schema_privilege('mcp_catalog_runtime','eighti','CREATE') OR pg_has_role('mcp_catalog_runtime','eighti_owner','MEMBER') OR pg_has_role('mcp_catalog_runtime','eighti_migrator','MEMBER') THEN RAISE EXCEPTION 'runtime gained migration authority'; END IF;
END $catalog_preservation$;
