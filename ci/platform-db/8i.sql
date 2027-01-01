create schema core;
create table core.agent_identities(agent_ref text,display_name text,role_title text,avatar_url text,public_enabled boolean,tenant_ref text);
create table core.agent_presence(agent_ref text,heartbeat_at timestamptz,reported_state text,activity_category text,status_started_at timestamptz,public_status_url text,public_work_url text);
create function api.current_user_id() returns uuid language sql as $$select (current_setting('request.jwt.claims')::jsonb->>'sub')::uuid$$;
create function core.can_access_tenant_resources(uuid,text) returns boolean language sql as $$select $1='00000000-0000-4000-8000-000000000001' and $2='org-a'$$;
grant usage on schema api,core to supabase_admin;
grant select on all tables in schema core to supabase_admin;
insert into core.agent_identities values ('pilot','Pilot','','',true,'org-a');
insert into core.agent_presence values ('pilot',now(),'online','test',now(),'','');
