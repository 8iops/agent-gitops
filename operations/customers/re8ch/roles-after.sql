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
