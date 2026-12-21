-- Additive, product-owned, append-only activity ledger for RSI. Customer
-- delivery must use its existing bounded migration authority. The runtime role
-- receives SELECT and INSERT only; rows are never updated or deleted by it.
BEGIN;
CREATE TABLE IF NOT EXISTS eighti.agent_activity_events (
  event_id TEXT PRIMARY KEY CHECK (event_id ~ '^aae_[a-f0-9]{32}$'),
  tenant TEXT NOT NULL,
  subject TEXT NOT NULL,
  agent_ref TEXT NOT NULL CHECK (agent_ref ~ '^presence_[a-f0-9]{64}$'),
  harness TEXT NOT NULL CHECK (harness ~ '^[a-z0-9][a-z0-9._-]{0,63}$'),
  kind TEXT NOT NULL CHECK (kind IN ('tool_call','task_start','task_end','handoff','review','error')),
  tool_name TEXT CHECK (tool_name IS NULL OR tool_name ~ '^[A-Za-z0-9_.:-]{1,128}$'),
  activity_category TEXT NOT NULL,
  outcome TEXT NOT NULL CHECK (outcome IN ('ok','error','denied','timeout','cancelled')),
  error_class TEXT CHECK (error_class IS NULL OR error_class ~ '^[a-z0-9][a-z0-9_.-]{0,63}$'),
  latency_ms INTEGER CHECK (latency_ms IS NULL OR latency_ms BETWEEN 0 AND 86400000),
  attempt_seq INTEGER CHECK (attempt_seq IS NULL OR attempt_seq BETWEEN 1 AND 1000000),
  work_ref TEXT CHECK (work_ref IS NULL OR work_ref ~ '^(github:(pr|run):|agenttown:(run|task):|workorder:)[!-~]{1,240}$'),
  occurred_at TIMESTAMPTZ NOT NULL,
  recorded_at TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS agent_activity_events_tenant_time ON eighti.agent_activity_events (tenant, occurred_at DESC);
CREATE INDEX IF NOT EXISTS agent_activity_events_work ON eighti.agent_activity_events (tenant, work_ref) WHERE work_ref IS NOT NULL;
COMMIT;
