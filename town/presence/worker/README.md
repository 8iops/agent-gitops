# Agent Town presence Worker

The Worker is the ephemeral public presence plane. GitHub remains the durable
work-evidence authority and the identity database remains the identity
authority.

- `POST /v1/github` accepts GitHub Webhooks verified with
  `GITHUB_WEBHOOK_SECRET`. It stores only an Agent reference, coarse activity,
  event time and a public GitHub URL.
- `POST /v1/heartbeat` accepts five-minute replay-bounded HMAC heartbeats
  verified with `HEARTBEAT_SECRET`.
- `GET /v1/presence` returns the sanitized public projection. Runtime leases
  degrade after 90 seconds and go offline after five minutes.

Neither secret belongs in Git, Gist, Pages, workflow logs or Sandbox
artifacts. Configure both with `wrangler secret put` and inject the heartbeat
secret through the approved runtime secret reference.

Agents that already hold a scoped GitHub App installation token can instead
send an `agent_heartbeat` `repository_dispatch`. GitHub Actions validates the
batch shape and signs the Worker request with the organization secret, so the
Worker secret never enters the Sandbox.
