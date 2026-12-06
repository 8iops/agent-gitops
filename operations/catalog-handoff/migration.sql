-- Catalog object ownership transfer; never replay the historical v2/v3 bootstrap.
-- Execute on re8ch_billing through the governed database API as one transaction.
-- Shared schemas, canonical identity, runtime grants and application data stay intact.
SET LOCAL createrole_self_grant = '';
SET LOCAL lock_timeout = '5s';
SET LOCAL statement_timeout = '30s';
SELECT pg_advisory_xact_lock(732846102);
DO $handoff$
DECLARE
  names text[] := ARRAY['mcp_servers','mcp_tools','mcp_server_revisions',
    'mcp_revision_tools','mcp_active_revisions','mcp_catalog_outbox',
    'mcp_catalog_registrations','mcp_revision_audiences','active_mcp_catalog'];
  signatures text[] := ARRAY[
    'bifurcate.valid_mcp_upstream_definition(jsonb)',
    'bifurcate.mcp_payload_has_no_sensitive_keys(jsonb)',
    'bifurcate.mcp_json_sha256(jsonb)',
    'bifurcate.reject_mcp_revision_payload_mutation()',
    'bifurcate.reject_sealed_mcp_revision_tool_mutation()',
    'bifurcate.notify_mcp_catalog_change()',
    'bifurcate_api.submit_mcp_server_revision(text,uuid,jsonb)',
    'bifurcate_api.request_mcp_catalog_registration(text,text,text,text,uuid,text,text,text)',
    'bifurcate_api.transition_mcp_catalog_registration(text,text,text,uuid,text)',
    'bifurcate_api.activate_mcp_catalog_revision(text,uuid,text)',
    'bifurcate_api.claim_mcp_catalog_projection_events(integer)',
    'bifurcate_api.ack_mcp_catalog_projection_event(bigint)'];
  obj record;
  item text;
  old_owner oid := 're8ch_billing_migrator'::regrole;
  target_owner oid;
  executor oid := current_user::regrole;
  before_state jsonb;
  after_state jsonb;
BEGIN
  IF current_user NOT IN ('supabase_admin','postgres') THEN RAISE EXCEPTION 'unreviewed database executor'; END IF;
  IF current_database() <> 're8ch_billing' THEN
    RAISE EXCEPTION 'wrong database';
  END IF;
  IF to_regclass('bifurcate.mcp_revision_audiences') IS NULL OR NOT EXISTS (
    SELECT FROM pg_attribute WHERE attrelid=to_regclass('bifurcate.active_mcp_catalog')
      AND attname='audience_org_ref' AND NOT attisdropped
  ) OR to_regprocedure('bifurcate.notify_mcp_catalog_change()') IS NULL THEN
    RAISE EXCEPTION 'audience and commit-notification prerequisites missing';
  END IF;
  -- Refuse unreviewed schema drift or a partial/foreign ownership handoff.
  IF EXISTS (SELECT FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace
      WHERE n.nspname='bifurcate' AND c.relkind IN ('r','v','S')
      AND c.relname LIKE 'mcp_%' AND c.relname <> ALL(names)
      AND c.relname <> 'mcp_catalog_outbox_event_id_seq') THEN
    RAISE EXCEPTION 'unexpected catalog relation';
  END IF;
  FOREACH item IN ARRAY names LOOP
    IF to_regclass('bifurcate.'||item) IS NULL THEN
      RAISE EXCEPTION 'missing catalog relation %',item;
    END IF;
  END LOOP;
  -- Snapshot definitions and all non-owner effective ACL entries. Also snapshot
  -- unrelated objects so a future edit cannot silently broaden the handoff.
  CREATE TEMP TABLE catalog_handoff_objects ON COMMIT DROP AS
    SELECT c.oid,c.relname,c.relkind FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace
    WHERE n.nspname='bifurcate' AND (c.relname=ANY(names)
      OR c.relname='mcp_catalog_outbox_event_id_seq') AND c.relkind IN ('r','v','S');
  FOREACH item IN ARRAY signatures LOOP
    IF to_regprocedure(item) IS NULL THEN RAISE EXCEPTION 'missing exact function %',item; END IF;
  END LOOP;
  CREATE TEMP TABLE catalog_handoff_functions ON COMMIT DROP AS
    SELECT to_regprocedure(signature)::oid AS oid FROM unnest(signatures) signature;
  IF to_regprocedure('bifurcate.force_admin_audience_pending()') IS NOT NULL THEN
    INSERT INTO catalog_handoff_functions VALUES(to_regprocedure('bifurcate.force_admin_audience_pending()')::oid);
  END IF;
  IF (SELECT count(*) FROM catalog_handoff_objects) <> 10
      OR (SELECT count(*) FROM catalog_handoff_functions) NOT IN (12,13) THEN
    RAISE EXCEPTION 'unexpected object count';
  END IF;
  FOREACH item IN ARRAY ARRAY['re8ch_catalog_owner','re8ch_catalog_migrator'] LOOP
    IF NOT EXISTS (SELECT FROM pg_roles WHERE rolname=item) THEN
      EXECUTE format('CREATE ROLE %I NOLOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOREPLICATION NOBYPASSRLS',item);
    END IF;
    IF EXISTS (SELECT FROM pg_roles WHERE rolname=item AND
        (rolcanlogin OR rolsuper OR rolcreatedb OR rolcreaterole OR rolreplication OR rolbypassrls)) THEN
      RAISE EXCEPTION 'unexpected elevated role %',item;
    END IF;
  END LOOP;
  target_owner := 're8ch_catalog_owner'::regrole;
  -- PostgreSQL gives a non-superuser creator an ADMIN-only grant from the
  -- bootstrap superuser. It is administration, not inherited Catalog access.
  IF EXISTS (SELECT FROM pg_auth_members WHERE roleid='re8ch_catalog_migrator'::regrole
      AND NOT (member=executor AND grantor=10 AND admin_option AND NOT inherit_option AND NOT set_option))
    OR EXISTS (SELECT FROM pg_auth_members WHERE roleid=target_owner AND NOT (
      (member='re8ch_catalog_migrator'::regrole AND grantor=executor AND NOT admin_option AND inherit_option AND set_option)
      OR (member=executor AND grantor=10 AND admin_option AND NOT inherit_option AND NOT set_option)))
    OR EXISTS (SELECT FROM pg_auth_members WHERE member IN
      (target_owner,'re8ch_catalog_migrator'::regrole) AND roleid<>target_owner) THEN
    RAISE EXCEPTION 'unexpected catalog role membership';
  END IF;
  IF EXISTS (SELECT FROM pg_class c WHERE c.relowner IN (target_owner,'re8ch_catalog_migrator'::regrole)
      AND c.oid NOT IN (SELECT oid FROM catalog_handoff_objects)
      AND c.oid NOT IN (SELECT base.reltoastrelid FROM pg_class base JOIN catalog_handoff_objects o ON o.oid=base.oid)
      AND NOT EXISTS (SELECT FROM pg_index i WHERE i.indexrelid=c.oid AND
        (i.indrelid IN (SELECT oid FROM catalog_handoff_objects) OR i.indrelid IN
          (SELECT base.reltoastrelid FROM pg_class base JOIN catalog_handoff_objects o ON o.oid=base.oid))))
    OR EXISTS (SELECT FROM pg_proc p WHERE p.proowner IN (target_owner,'re8ch_catalog_migrator'::regrole)
      AND p.oid NOT IN (SELECT oid FROM catalog_handoff_functions))
    OR EXISTS (SELECT FROM pg_namespace WHERE nspowner IN (target_owner,'re8ch_catalog_migrator'::regrole))
    OR EXISTS (SELECT FROM pg_database WHERE datdba IN (target_owner,'re8ch_catalog_migrator'::regrole))
    OR EXISTS (SELECT FROM pg_class c CROSS JOIN LATERAL aclexplode(c.relacl) a
      WHERE a.grantee IN (target_owner,'re8ch_catalog_migrator'::regrole) AND c.oid NOT IN (SELECT oid FROM catalog_handoff_objects))
    OR EXISTS (SELECT FROM pg_proc p CROSS JOIN LATERAL aclexplode(p.proacl) a
      WHERE a.grantee IN (target_owner,'re8ch_catalog_migrator'::regrole) AND p.oid NOT IN (SELECT oid FROM catalog_handoff_functions))
    OR EXISTS (SELECT FROM pg_namespace n CROSS JOIN LATERAL aclexplode(n.nspacl) a
      WHERE a.grantee IN (target_owner,'re8ch_catalog_migrator'::regrole)
        AND (n.nspname NOT IN ('bifurcate','bifurcate_api') OR a.privilege_type<>'USAGE'))
    OR EXISTS (SELECT FROM pg_default_acl d CROSS JOIN LATERAL aclexplode(d.defaclacl) a
      WHERE a.grantee IN (target_owner,'re8ch_catalog_migrator'::regrole)) THEN
    RAISE EXCEPTION 'unexpected existing Catalog role ownership or direct grant';
  END IF;
  GRANT re8ch_catalog_owner TO re8ch_catalog_migrator
    WITH ADMIN FALSE, INHERIT TRUE, SET TRUE GRANTED BY CURRENT_USER;
  IF NOT (SELECT rolsuper FROM pg_roles WHERE oid=executor) THEN
    GRANT re8ch_catalog_owner TO CURRENT_USER
      WITH ADMIN FALSE, INHERIT TRUE, SET TRUE GRANTED BY CURRENT_USER;
  END IF;
  FOREACH item IN ARRAY names LOOP
    EXECUTE format('LOCK TABLE bifurcate.%I IN SHARE ROW EXCLUSIVE MODE',item);
  END LOOP;
  CREATE TEMP TABLE catalog_handoff_rows(name text PRIMARY KEY, fingerprint text) ON COMMIT DROP;
  FOREACH item IN ARRAY names LOOP
    EXECUTE format('INSERT INTO catalog_handoff_rows SELECT %L, md5(coalesce(string_agg(h,'''' ORDER BY h),'''')) FROM (SELECT md5(to_jsonb(t)::text) h FROM bifurcate.%I t ORDER BY h) q',item,item);
  END LOOP;
  -- The helper view is temporary and is removed with the transaction.
  CREATE TEMP VIEW catalog_handoff_snapshot AS
    SELECT jsonb_build_object(
      'schemaAcls',(SELECT jsonb_agg(jsonb_build_array(n.oid,a.grantee,a.privilege_type,a.is_grantable) ORDER BY n.oid,a.grantee,a.privilege_type)
        FROM pg_namespace n CROSS JOIN LATERAL aclexplode(coalesce(n.nspacl,acldefault('n',n.nspowner))) a
        WHERE n.nspname IN ('bifurcate','bifurcate_api') AND NOT EXISTS
          (SELECT FROM pg_roles r WHERE r.rolname='re8ch_catalog_owner' AND r.oid=a.grantee)),
      'definitions',(SELECT jsonb_agg(jsonb_build_array(p.oid,p.prosrc,p.prosecdef,p.proconfig) ORDER BY p.oid)
        FROM pg_proc p JOIN catalog_handoff_functions f USING(oid)),
      'view',pg_get_viewdef('bifurcate.active_mcp_catalog'::regclass,true),
      'triggers',(SELECT jsonb_agg(jsonb_build_array(t.oid,pg_get_triggerdef(t.oid),t.tgenabled) ORDER BY t.oid)
        FROM pg_trigger t WHERE t.tgrelid IN (SELECT oid FROM catalog_handoff_objects) AND NOT t.tgisinternal),
      'relationAcls',(SELECT jsonb_agg(jsonb_build_array(c.oid,a.grantee,a.privilege_type,a.is_grantable)
          ORDER BY c.oid,a.grantee,a.privilege_type)
        FROM pg_class c JOIN catalog_handoff_objects o USING(oid)
        CROSS JOIN LATERAL aclexplode(coalesce(c.relacl,acldefault(CASE WHEN c.relkind='S' THEN 'S'::"char" ELSE 'r'::"char" END,c.relowner))) a
        WHERE a.grantee <> c.relowner AND a.grantee <> (SELECT oid FROM pg_roles WHERE rolname='re8ch_billing_migrator')),
      'functionAcls',(SELECT jsonb_agg(jsonb_build_array(p.oid,a.grantee,a.privilege_type,a.is_grantable)
          ORDER BY p.oid,a.grantee,a.privilege_type)
        FROM pg_proc p JOIN catalog_handoff_functions f USING(oid)
        CROSS JOIN LATERAL aclexplode(coalesce(p.proacl,acldefault('f',p.proowner))) a
        WHERE a.grantee <> p.proowner AND a.grantee <> (SELECT oid FROM pg_roles WHERE rolname='re8ch_billing_migrator')),
      'otherRelations',(SELECT jsonb_agg(jsonb_build_array(c.oid,c.relowner,c.relacl) ORDER BY c.oid)
        FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace
        WHERE n.nspname IN ('bifurcate','bifurcate_api') AND c.relkind IN ('r','v','S')
          AND c.oid NOT IN (SELECT oid FROM catalog_handoff_objects)),
      'otherFunctions',(SELECT jsonb_agg(jsonb_build_array(p.oid,p.proowner,p.proacl,p.prosrc) ORDER BY p.oid)
        FROM pg_proc p JOIN pg_namespace n ON n.oid=p.pronamespace
        WHERE n.nspname IN ('bifurcate','bifurcate_api') AND p.oid NOT IN (SELECT oid FROM catalog_handoff_functions))
    ) AS state;
  SELECT state INTO before_state FROM catalog_handoff_snapshot;
  CREATE TEMP TABLE catalog_handoff_schema_create ON COMMIT DROP AS
    SELECT nspname,has_schema_privilege('re8ch_catalog_owner',oid,'CREATE') AS allowed
    FROM pg_namespace WHERE nspname IN ('bifurcate','bifurcate_api');
  GRANT USAGE,CREATE ON SCHEMA bifurcate,bifurcate_api TO re8ch_catalog_owner;
  -- Existing billing/schema administrators remain host administrators. The new
  -- role owns only the named Catalog objects, not these shared schemas.
  FOR obj IN SELECT c.* FROM pg_class c JOIN catalog_handoff_objects o USING(oid) ORDER BY c.relkind,c.relname LOOP
    IF obj.relowner NOT IN (old_owner,target_owner) THEN RAISE EXCEPTION 'unexpected owner of %',obj.relname; END IF;
    IF obj.relkind='S' THEN CONTINUE; END IF; -- owned sequence follows its table
    EXECUTE format('ALTER %s bifurcate.%I OWNER TO re8ch_catalog_owner',CASE WHEN obj.relkind='v' THEN 'VIEW' ELSE 'TABLE' END,obj.relname);
  END LOOP;
  FOR obj IN SELECT p.oid,p.proowner FROM pg_proc p JOIN catalog_handoff_functions f USING(oid) LOOP
    IF obj.proowner NOT IN (old_owner,target_owner) THEN RAISE EXCEPTION 'unexpected function owner'; END IF;
    EXECUTE format('ALTER FUNCTION %s OWNER TO re8ch_catalog_owner',obj.oid::regprocedure);
  END LOOP;
  FOR obj IN SELECT * FROM catalog_handoff_schema_create WHERE NOT allowed LOOP
    EXECUTE format('REVOKE CREATE ON SCHEMA %I FROM re8ch_catalog_owner',obj.nspname);
  END LOOP;
  SELECT state INTO after_state FROM catalog_handoff_snapshot;
  IF before_state IS DISTINCT FROM after_state THEN RAISE EXCEPTION 'definition, runtime ACL or unrelated object changed'; END IF;
  FOREACH item IN ARRAY names LOOP
    EXECUTE format('SELECT md5(coalesce(string_agg(h,'''' ORDER BY h),'''')) FROM (SELECT md5(to_jsonb(t)::text) h FROM bifurcate.%I t ORDER BY h) q',item) INTO obj;
    IF obj.md5 IS DISTINCT FROM (SELECT fingerprint FROM catalog_handoff_rows WHERE name=item) THEN
      RAISE EXCEPTION 'catalog data changed';
    END IF;
  END LOOP;
  IF EXISTS (SELECT FROM pg_class c JOIN catalog_handoff_objects o USING(oid) WHERE c.relowner<>target_owner)
    OR EXISTS (SELECT FROM pg_proc p JOIN catalog_handoff_functions f USING(oid) WHERE p.proowner<>target_owner) THEN
    RAISE EXCEPTION 'incomplete ownership transfer';
  END IF;
  IF NOT (SELECT rolsuper FROM pg_roles WHERE oid=executor) THEN
    REVOKE re8ch_catalog_owner FROM CURRENT_USER GRANTED BY CURRENT_USER RESTRICT;
    IF EXISTS (SELECT FROM pg_auth_members WHERE roleid=target_owner AND member=executor AND grantor=executor) THEN
      RAISE EXCEPTION 'temporary executor SET authority survived';
    END IF;
  END IF;
  DROP VIEW catalog_handoff_snapshot;
END
$handoff$;
SELECT 'catalog-object-ownership-v1' AS migration, '8iops/agent-gitops' AS source_authority, 'verified' AS result;
