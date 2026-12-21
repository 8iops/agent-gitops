BEGIN;
CREATE TABLE IF NOT EXISTS eighti.hive_presence (
 tenant text NOT NULL, route_ref text NOT NULL, seen_at timestamptz NOT NULL DEFAULT now(),
 PRIMARY KEY(tenant,route_ref), FOREIGN KEY(tenant,route_ref) REFERENCES eighti.inbox_routes
);
CREATE TABLE IF NOT EXISTS eighti.hive_turns (
 message_ref text PRIMARY KEY REFERENCES eighti.inbox_messages,
 state text NOT NULL CHECK(state in ('working','completed','deferred')),
 updated_at timestamptz NOT NULL DEFAULT now(),
 reply text NOT NULL DEFAULT '' CHECK(octet_length(reply)<=32768),
 tools jsonb NOT NULL DEFAULT '[]' CHECK(jsonb_typeof(tools)='array')
);
COMMIT;
