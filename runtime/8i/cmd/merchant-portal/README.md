# Merchant Portal

One deployment provides a single PG Identity login and a stateless
`/mcp` endpoint. Build from reviewed main via `merchant-portal-release.yml`.
The image runs as UID 65532 on port 8787. Keep a single replica with a
Recreate rollout for the ephemeral operator sessions and per-session ownership.
The controller in each browser pod is the final arbiter and starts paused.

- Configure MERCHANT_ORIGIN with the exact public HTTPS origin, no trailing slash.
  Register a PG Identity public PKCE application for its exact `/login/callback`
  and set MERCHANT_CLIENT_ID. Set MERCHANT_SUBJECT to the approved user's
  PG Identity UUID. Every request requires the current re8ch admin membership.
- Set MERCHANT_ACCOUNTS to a comma-separated list of
  `platform:account:namespace` entries. Omit the final segment only when
  MERCHANT_NAMESPACE supplies the default. Labels are unique across namespaces.
  The existing PDD deployment is outside this portal.
- Provide TLS_CERT_FILE and TLS_KEY_FILE for the listener. Only set
  MERCHANT_INTERNAL_HTTP=true behind a TLS-terminating Pillars proxy with
  ingress restricted to that proxy. Preserve Origin, Authorization, cookies,
  callback parameters and Location headers. Reject oversized requests and do
  not record tokens, login query strings or input bodies.
- Mount MERCHANT_CLIENT_CERT_FILE and MERCHANT_CLIENT_KEY_FILE for mTLS to
  the workspace controllers. The client CN is merchant-portal. Server names
  are pinned to merchant-PLATFORM-ACCOUNT.re8ch.com and verified against system
  roots or MERCHANT_CA_FILE. Client certificates reload on new handshakes.

Only the web session can take control, access frames, type, click and resume.
Logout, browser closure and session expiry do not give control back to the
agent. A new session can reclaim an abandoned workspace after logout or expiry.
Agent calls require a bearer and can only list workspaces, observe their
page category, open the platform homepage or select a predefined destination.
No browser storage, screenshots or page content enter MCP responses.

The image bundles noVNC locally via npm ci --ignore-scripts and npm run build.
Pillars must preserve HTTP/1.1 WebSocket upgrades and the binary subprotocol
on GET /operator/desktop?workspace=PLATFORM:ACCOUNT. The controller must
reject upgrades unless paused, close the desktop before resuming the agent
and expose only binary RFB to the portal over the existing mTLS connection.

`merchant_batch_status` observes all configured workspaces by default. Pass
`workspaces` to select a non-empty unique subset. At most three batch probes
run across the portal, with three seconds per probe and 24 seconds per batch.
Each workspace reports observed, skipped (manual or busy), unavailable or
timeout. Health describes page conditions only. Missing or unsupported health
returns unknown. Neither ready nor complete establishes an authenticated login.
