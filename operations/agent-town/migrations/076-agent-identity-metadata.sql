-- Reviewed queue identity metadata only. Execute once through the governed
-- re8ch_identity plan/apply protocol; the outer operator transaction owns custody.
-- No users, sessions, runtime bindings, presence, privileges or original rows change.
DO $seed$
DECLARE
  roster jsonb := $roster$[{"agent_ref":"centurion-bioluminescence","display_name":"Bioluminescence","role_title":"Product contributor"},{"agent_ref":"centurion-blizzard","display_name":"Blizzard","role_title":"Product contributor"},{"agent_ref":"centurion-bloom","display_name":"Bloom","role_title":"Product contributor"},{"agent_ref":"centurion-chinook","display_name":"Chinook","role_title":"Product contributor"},{"agent_ref":"centurion-cyclone","display_name":"Cyclone","role_title":"Product contributor"},{"agent_ref":"centurion-downwelling","display_name":"Downwelling","role_title":"Product contributor"},{"agent_ref":"centurion-ekman","display_name":"Ekman","role_title":"Product contributor"},{"agent_ref":"centurion-erosion","display_name":"Erosion","role_title":"Product contributor"},{"agent_ref":"centurion-faulting","display_name":"Faulting","role_title":"Product contributor"},{"agent_ref":"centurion-folding","display_name":"Folding","role_title":"Product contributor"},{"agent_ref":"centurion-germination","display_name":"Germination","role_title":"Product contributor"},{"agent_ref":"centurion-halo","display_name":"Halo","role_title":"Product contributor"},{"agent_ref":"centurion-karstification","display_name":"Karstification","role_title":"Product contributor"},{"agent_ref":"centurion-langmuir","display_name":"Langmuir","role_title":"Product contributor"},{"agent_ref":"centurion-lightning","display_name":"Lightning","role_title":"Product contributor"},{"agent_ref":"centurion-maelstrom","display_name":"Maelstrom","role_title":"Product contributor"},{"agent_ref":"centurion-metamorphosis","display_name":"Metamorphosis","role_title":"Product contributor"},{"agent_ref":"centurion-migration","display_name":"Migration","role_title":"Product contributor"},{"agent_ref":"centurion-monsoon","display_name":"Monsoon","role_title":"Product contributor"},{"agent_ref":"centurion-mycorrhiza","display_name":"Mycorrhiza","role_title":"Product contributor"},{"agent_ref":"centurion-neaptide","display_name":"Neaptide","role_title":"Product contributor"},{"agent_ref":"centurion-orogeny","display_name":"Orogeny","role_title":"Product contributor"},{"agent_ref":"centurion-phototropism","display_name":"Phototropism","role_title":"Product contributor"},{"agent_ref":"centurion-pollination","display_name":"Pollination","role_title":"Product contributor"},{"agent_ref":"centurion-rainbow","display_name":"Rainbow","role_title":"Product contributor"},{"agent_ref":"centurion-sedimentation","display_name":"Sedimentation","role_title":"Product contributor"},{"agent_ref":"centurion-seiche","display_name":"Seiche","role_title":"Product contributor"},{"agent_ref":"centurion-seismicity","display_name":"Seismicity","role_title":"Product contributor"},{"agent_ref":"centurion-springtide","display_name":"Springtide","role_title":"Product contributor"},{"agent_ref":"centurion-subduction","display_name":"Subduction","role_title":"Product contributor"},{"agent_ref":"centurion-succession","display_name":"Succession","role_title":"Product contributor"},{"agent_ref":"centurion-symbiosis","display_name":"Symbiosis","role_title":"Product contributor"},{"agent_ref":"centurion-thermocline","display_name":"Thermocline","role_title":"Product contributor"},{"agent_ref":"centurion-thunderstorm","display_name":"Thunderstorm","role_title":"Product contributor"},{"agent_ref":"centurion-tsunami","display_name":"Tsunami","role_title":"Product contributor"},{"agent_ref":"centurion-uplift","display_name":"Uplift","role_title":"Product contributor"},{"agent_ref":"centurion-upwelling","display_name":"Upwelling","role_title":"Product contributor"},{"agent_ref":"centurion-virga","display_name":"Virga","role_title":"Product contributor"},{"agent_ref":"centurion-volcanism","display_name":"Volcanism","role_title":"Product contributor"},{"agent_ref":"centurion-waterspout","display_name":"Waterspout","role_title":"Product contributor"}]$roster$::jsonb;
  original_expected jsonb := $original$[{"agent_ref":"centurion-aurora","tenant_ref":"re8ch","display_name":"Aurora","role_title":"Coordinator"},{"agent_ref":"centurion-eclipse","tenant_ref":"re8ch","display_name":"Eclipse","role_title":"Security"},{"agent_ref":"centurion-magnetar","tenant_ref":"re8ch","display_name":"Magnetar","role_title":"Review"},{"agent_ref":"centurion-nebula","tenant_ref":"re8ch","display_name":"Nebula","role_title":"Implementation"},{"agent_ref":"centurion-pulsar","tenant_ref":"re8ch","display_name":"Pulsar","role_title":"Research"},{"agent_ref":"centurion-quasar","tenant_ref":"re8ch","display_name":"Quasar","role_title":"Planning"},{"agent_ref":"centurion-redshift","tenant_ref":"re8ch","display_name":"Redshift","role_title":"Release"},{"agent_ref":"centurion-solaris","tenant_ref":"re8ch","display_name":"Solaris","role_title":"Operations"},{"agent_ref":"centurion-supernova","tenant_ref":"re8ch","display_name":"Supernova","role_title":"Testing"},{"agent_ref":"centurion-zenith","tenant_ref":"re8ch","display_name":"Zenith","role_title":"Reporting"}]$original$::jsonb;
  original_refs text[];
  columns_observed jsonb;
  original_observed jsonb;
  original_before jsonb;
  original_after jsonb;
  defaults_observed jsonb;
  inserted_count integer;
BEGIN
  IF current_database() <> 're8ch_identity' THEN
    RAISE EXCEPTION 'queue identity seed requires the reviewed identity database';
  END IF;
  IF to_regclass('core.agent_identities') IS NULL THEN
    RAISE EXCEPTION 'queue identity schema is unavailable';
  END IF;
  PERFORM set_config('lock_timeout', '5s', true);
  LOCK TABLE core.agent_identities IN SHARE ROW EXCLUSIVE MODE;
  IF NOT EXISTS (SELECT 1 FROM pg_class WHERE oid='core.agent_identities'::regclass
      AND relkind='r' AND relowner='supabase_admin'::regrole AND relrowsecurity) THEN
    RAISE EXCEPTION 'queue identity owner or RLS contract drifted';
  END IF;
  SELECT jsonb_agg(jsonb_build_array(attname,atttypid::regtype::text,attnotnull,attnum) ORDER BY attnum)
    INTO columns_observed FROM pg_attribute
    WHERE attrelid='core.agent_identities'::regclass AND attnum>0 AND NOT attisdropped;
  IF columns_observed IS DISTINCT FROM $columns$[["agent_ref","text",true,1],["tenant_ref","text",true,2],["display_name","text",true,3],["role_title","text",true,4],["public_email","text",false,5],["avatar_url","text",false,6],["public_enabled","boolean",true,7],["created_at","timestamp with time zone",true,8],["updated_at","timestamp with time zone",true,9]]$columns$::jsonb THEN
    RAISE EXCEPTION 'queue identity columns differ from the reviewed schema';
  END IF;
  IF NOT EXISTS (SELECT 1 FROM pg_constraint WHERE conrelid='core.agent_identities'::regclass
        AND contype='p' AND conkey=ARRAY[1]::smallint[])
     OR NOT EXISTS (SELECT 1 FROM pg_constraint WHERE conrelid='core.agent_identities'::regclass
        AND contype='u' AND conkey=ARRAY[2,1]::smallint[])
     OR NOT EXISTS (SELECT 1 FROM pg_constraint WHERE conrelid='core.agent_identities'::regclass
        AND contype='f' AND conkey=ARRAY[2]::smallint[] AND confrelid='core.organizations'::regclass
        AND confkey=ARRAY[(SELECT attnum FROM pg_attribute WHERE attrelid='core.organizations'::regclass AND attname='tenant_ref')]::smallint[]) THEN
    RAISE EXCEPTION 'queue identity key or organization boundary drifted';
  END IF;
  SELECT jsonb_object_agg(a.attname,pg_get_expr(d.adbin,d.adrelid)) INTO defaults_observed
    FROM pg_attrdef d JOIN pg_attribute a ON a.attrelid=d.adrelid AND a.attnum=d.adnum
    WHERE d.adrelid='core.agent_identities'::regclass;
  IF defaults_observed IS DISTINCT FROM '{"created_at":"now()","updated_at":"now()","public_enabled":"true"}'::jsonb
     OR EXISTS (SELECT 1 FROM pg_trigger WHERE tgrelid='core.agent_identities'::regclass AND NOT tgisinternal) THEN
    RAISE EXCEPTION 'queue identity defaults or trigger side effects differ';
  END IF;
  IF NOT EXISTS (SELECT 1 FROM core.organizations WHERE tenant_ref='re8ch' AND status='active') THEN
    RAISE EXCEPTION 'the original queue organization is not active';
  END IF;
  SELECT array_agg(x.agent_ref ORDER BY x.agent_ref) INTO original_refs
    FROM jsonb_to_recordset(original_expected) AS x(agent_ref text);
  SELECT jsonb_agg(jsonb_build_object('agent_ref',i.agent_ref,'tenant_ref',i.tenant_ref,
      'display_name',i.display_name,'role_title',i.role_title) ORDER BY i.agent_ref),
      jsonb_agg(to_jsonb(i) ORDER BY i.agent_ref)
    INTO original_observed,original_before
    FROM core.agent_identities i WHERE i.agent_ref=ANY(original_refs);
  IF original_observed IS DISTINCT FROM original_expected THEN
    RAISE EXCEPTION 'the original ten queue identities differ from the reviewed baseline';
  END IF;
  IF jsonb_array_length(roster)<>40
     OR (SELECT count(DISTINCT x.agent_ref) FROM jsonb_to_recordset(roster) AS x(agent_ref text))<>40
     OR EXISTS (SELECT 1 FROM jsonb_to_recordset(roster) AS x(agent_ref text)
       WHERE x.agent_ref=ANY(original_refs) OR x.agent_ref !~ '^centurion-[a-z]+$') THEN
    RAISE EXCEPTION 'the approved logical identity roster is invalid';
  END IF;
  IF EXISTS (SELECT 1 FROM jsonb_to_recordset(roster) AS x(agent_ref text,display_name text,role_title text)
      JOIN core.agent_identities i USING(agent_ref)
      WHERE i.tenant_ref<>'re8ch' OR i.display_name IS DISTINCT FROM x.display_name
        OR i.role_title IS DISTINCT FROM x.role_title OR NOT i.public_enabled) THEN
    RAISE EXCEPTION 'an approved queue identity conflicts with an existing row';
  END IF;
  INSERT INTO core.agent_identities(agent_ref,tenant_ref,display_name,role_title)
    SELECT x.agent_ref,'re8ch',x.display_name,x.role_title
      FROM jsonb_to_recordset(roster) AS x(agent_ref text,display_name text,role_title text)
    ON CONFLICT (agent_ref) DO NOTHING;
  GET DIAGNOSTICS inserted_count=ROW_COUNT;
  IF (SELECT count(*) FROM jsonb_to_recordset(roster) AS x(agent_ref text,display_name text,role_title text)
        JOIN core.agent_identities i USING(agent_ref)
        WHERE i.tenant_ref='re8ch' AND i.display_name=x.display_name AND i.role_title=x.role_title AND i.public_enabled)<>40 THEN
    RAISE EXCEPTION 'the forty logical identities were not read back exactly';
  END IF;
  SELECT jsonb_agg(to_jsonb(i) ORDER BY i.agent_ref) INTO original_after
    FROM core.agent_identities i WHERE i.agent_ref=ANY(original_refs);
  IF original_after IS DISTINCT FROM original_before THEN
    RAISE EXCEPTION 'original queue identity rows changed; aborting the entire seed';
  END IF;
  RAISE NOTICE 'Approved logical queue identities registered: %, existing rows retained; runtime presence is not asserted',inserted_count;
END;
$seed$;
