# Dedicated tenant channels

This compatibility migration belongs to 8i. The existing Identity database
supplier publishes the identical SQL through its named migration Job.
Do not replay the historical AgentTown migrations. The operator must verify
the current mailbox and runtime binding before approving the SQL101 grant.

A new eligible one-time-link grant provisions a private queue identity and
a dedicated channel in the same transaction. The sealed email supplies the
reference. The source commitment binds tenant, user, runtime and sandbox.
Existing identities are never adopted, moved or re-enabled. No public
presence is created. A queue row is not permission to deliver or execute.

For an existing eligible grant the original owner may call
`POST /identity/rest/v1/rpc/provision_tenant_agent_channel` with only
`p_id` set to the authorization UUID through the authenticated owner flow.
The receipt must match the verified agent, channel, tenant and grant.
No service key or agent session may stand in for the owner.

In a fresh disposable PostgreSQL cluster only, run `psql -X -v ON_ERROR_STOP=1
-v identity_fixture=/absolute/path/to/identity-gitops/sql/tests/101_identity_agent_authority.sql
-f test_channel.sql`. The fixture creates its own roles and applies SQL101.
