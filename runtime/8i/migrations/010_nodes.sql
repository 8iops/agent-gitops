-- Personal computers that run a local agent CLI for their owner. These tables are
-- separate from the inbox: a node never becomes a recipient of organization routes.
-- Identity owns pairing and credentials, so no secret is stored here.
-- Give the runtime SELECT, INSERT and UPDATE on both tables.
BEGIN;
CREATE TABLE IF NOT EXISTS eighti.nodes (
 node_ref text PRIMARY KEY, tenant text NOT NULL, owner text NOT NULL,
 name text NOT NULL CHECK (length(name) BETWEEN 1 AND 60),
 platform text NOT NULL CHECK (platform IN ('macos','linux')),
 agents jsonb NOT NULL DEFAULT '[]' CHECK (jsonb_typeof(agents)='array'),
 created_at timestamptz NOT NULL DEFAULT now(), seen_at timestamptz, revoked_at timestamptz
);
CREATE INDEX IF NOT EXISTS nodes_owner ON eighti.nodes (tenant, owner) WHERE revoked_at IS NULL;
CREATE TABLE IF NOT EXISTS eighti.node_tasks (
 task_ref text PRIMARY KEY, node_ref text NOT NULL REFERENCES eighti.nodes,
 request_key text NOT NULL, agent text NOT NULL, body text NOT NULL,
 state text NOT NULL DEFAULT 'queued' CHECK (state IN
  ('queued','received','working','completed','failed','declined','interrupted','cancelled','expired')),
 reply text NOT NULL DEFAULT '' CHECK (octet_length(reply)<=32768),
 steps jsonb NOT NULL DEFAULT '[]' CHECK (jsonb_typeof(steps)='array'),
 created_at timestamptz NOT NULL DEFAULT now(), updated_at timestamptz NOT NULL DEFAULT now(),
 UNIQUE (node_ref, request_key)
);
CREATE INDEX IF NOT EXISTS node_tasks_recent ON eighti.node_tasks (node_ref, created_at DESC);
COMMIT;
