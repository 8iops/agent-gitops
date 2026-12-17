BEGIN;
CREATE TABLE IF NOT EXISTS eighti.world_events(
 seq bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY, tenant text NOT NULL, subject text NOT NULL,
 ref text NOT NULL, kind text NOT NULL, trace text NOT NULL, detail jsonb NOT NULL,
 happened timestamptz NOT NULL DEFAULT clock_timestamp());
CREATE INDEX IF NOT EXISTS world_reader ON eighti.world_events(tenant,subject,seq);
CREATE INDEX IF NOT EXISTS world_expiry ON eighti.world_events(happened);
CREATE TABLE IF NOT EXISTS eighti.world_commands(
 tenant text NOT NULL, subject text NOT NULL, ref text NOT NULL, id uuid NOT NULL,
 action text NOT NULL, payload text NOT NULL, created timestamptz NOT NULL DEFAULT now(),
 receipt text, PRIMARY KEY(tenant,subject,id));
CREATE OR REPLACE FUNCTION eighti.world_presence() RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE a eighti.agent_sessions;
BEGIN
 IF TG_OP='DELETE' THEN a:=OLD; ELSE a:=NEW; END IF;
 PERFORM pg_advisory_xact_lock(hashtextextended(a.tenant||':'||a.subject,813));
 INSERT INTO eighti.world_events(tenant,subject,ref,kind,trace,detail)
 VALUES(a.tenant,a.subject,a.session_ref,CASE WHEN TG_OP='DELETE' THEN 'ended' ELSE 'presence' END,a.session_ref,
 jsonb_build_object('agentRef',a.session_ref,'displayName',a.display_name,'state',a.reported_state,'activityCategory',a.activity_category,'heartbeatAt',a.heartbeat_at,'expiresAt',a.expires_at));
 RETURN NULL;
END $$;
DROP TRIGGER IF EXISTS world_presence ON eighti.agent_sessions;
CREATE TRIGGER world_presence AFTER INSERT OR UPDATE OR DELETE ON eighti.agent_sessions FOR EACH ROW EXECUTE FUNCTION eighti.world_presence();
COMMIT;
