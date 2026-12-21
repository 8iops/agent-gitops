BEGIN;
CREATE TABLE IF NOT EXISTS eighti.hive_events (
 tenant text NOT NULL, route_ref text NOT NULL, event_key text NOT NULL,
 occurred_at timestamptz NOT NULL, entry jsonb NOT NULL,
 received_at timestamptz NOT NULL DEFAULT now(),
 PRIMARY KEY(tenant,route_ref,event_key),
 FOREIGN KEY(tenant,route_ref) REFERENCES eighti.inbox_routes,
 CHECK (jsonb_typeof(entry)='object')
);
CREATE INDEX IF NOT EXISTS hive_events_timeline ON eighti.hive_events(tenant,route_ref,occurred_at DESC,event_key DESC);
CREATE INDEX IF NOT EXISTS inbox_sender_history ON eighti.inbox_messages(tenant,route_ref,sender,created_at DESC,message_ref DESC);
COMMIT;
