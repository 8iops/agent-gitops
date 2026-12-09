-- Apply using the customer's reviewed migration identity, never the runtime role.
BEGIN;
CREATE SCHEMA IF NOT EXISTS eighti;
CREATE TABLE IF NOT EXISTS eighti.dynamic_skills (
 ref TEXT PRIMARY KEY, tenant TEXT NOT NULL, name TEXT NOT NULL,
 version INTEGER NOT NULL, description TEXT NOT NULL, workflow TEXT NOT NULL,
 status TEXT NOT NULL CHECK(status IN ('Pending','Published','Revoked')),
 subject TEXT NOT NULL, reviewer TEXT, created_at TEXT NOT NULL, reviewed_at TEXT,
 owner_subject TEXT NOT NULL DEFAULT '', UNIQUE(tenant,name,version));
CREATE INDEX IF NOT EXISTS dynamic_skills_visible ON eighti.dynamic_skills(tenant,status,name,version);
CREATE TABLE IF NOT EXISTS eighti.agent_sessions (
 session_ref TEXT PRIMARY KEY, tenant TEXT NOT NULL, subject TEXT NOT NULL,
 display_name TEXT NOT NULL, activity_category TEXT NOT NULL,
 heartbeat_at TIMESTAMPTZ NOT NULL DEFAULT now(), expires_at TIMESTAMPTZ NOT NULL);
CREATE INDEX IF NOT EXISTS agent_sessions_visible ON eighti.agent_sessions(tenant,expires_at);
CREATE TABLE IF NOT EXISTS eighti.operations (
 operation_id TEXT PRIMARY KEY,tenant TEXT NOT NULL,subject TEXT NOT NULL,
 method TEXT NOT NULL,path TEXT NOT NULL,state TEXT NOT NULL CHECK(state IN ('Pending','Completed','Rejected','Unknown')),
 status INTEGER,response JSONB,created_at TIMESTAMPTZ NOT NULL DEFAULT now(),finished_at TIMESTAMPTZ);
CREATE TABLE IF NOT EXISTS eighti.mutation_plans (
 hash TEXT PRIMARY KEY,tenant TEXT NOT NULL,subject TEXT NOT NULL,
 expires_at TIMESTAMPTZ NOT NULL,plan JSONB NOT NULL,state TEXT NOT NULL,
 idempotency_key TEXT,result JSONB,updated_at TIMESTAMPTZ NOT NULL DEFAULT now(),
 UNIQUE(tenant,subject,idempotency_key));
CREATE TABLE IF NOT EXISTS eighti.collaboration_connections (
 ref TEXT PRIMARY KEY,tenant TEXT NOT NULL,subject TEXT NOT NULL,
 provider_credential_ref TEXT NOT NULL,scopes JSONB NOT NULL,state TEXT NOT NULL CHECK(state IN ('Ready','Revoked','ReauthorizationRequired')),
 account_id TEXT NOT NULL,expires_at TIMESTAMPTZ NOT NULL,created_at TIMESTAMPTZ NOT NULL DEFAULT now());
CREATE INDEX IF NOT EXISTS collaboration_owner ON eighti.collaboration_connections(tenant,subject);
COMMIT;
