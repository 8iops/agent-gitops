-- Additive, product-owned migration. Customer delivery must use its existing
-- bounded migration authority, never a runtime credential.
BEGIN;
ALTER TABLE eighti.agent_sessions ADD COLUMN IF NOT EXISTS reported_state TEXT NOT NULL DEFAULT 'working' CHECK (reported_state IN ('idle','working','waiting','degraded','offline'));
ALTER TABLE eighti.agent_sessions ADD COLUMN IF NOT EXISTS status_started_at TIMESTAMPTZ NOT NULL DEFAULT now();
COMMIT;
