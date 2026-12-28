# Merchant Stagehand provider

For multi-account inspection with `merchant_batch_status`, use the [Merchant Portal MCP](../merchant-portal/README.md#agent-tools). This provider serves a single workspace.

Publish the main revision via `merchant-mcp-release.yml`. Use the attested
`ghcr.io/8iops/merchant-mcp@sha256:…` image with its default entrypoint, UID
65532. It listens on HTTPS port 8787. Set TLS_CERT_FILE and TLS_KEY_FILE to
the projected certificate chain and private key paths. Use HTTPS probes.
The process reloads these files at handshake time and fails closed.
Only this process and the corresponding
controller may share the writable Unix socket directory at `/run/merchant`.
The provider sends empty POSTs to the controller's `stagehand.sock` at
`/agent/observe`, `/agent/home` and `/agent/open`. The controller owns takeover
and may reject any call with HTTP 409. Keep Steel, CDP and the operator UI
off the public route.

Set WORKSPACE to A or B, MERCHANT_TENANT to re8ch, MERCHANT_SUBJECT to the
approved PG Identity subject for this workspace and MERCHANT_ORIGIN to its
exact HTTPS origin. Pin MERCHANT_OIDC_ISSUER, MERCHANT_OIDC_AUDIENCE and
MERCHANT_ORGANIZATION_RESOLVER to the reviewed PG Identity installation.
The stateless `/mcp` handler rechecks active membership and admin role on
every request. Serve the OAuth resource metadata at
`/.well-known/oauth-protected-resource/mcp` on the same origin.

GET `/livez` is process liveness only. GET `/openapi.json` describes the
BiziOps operations. The same document is available from the executable with
`-openapi`, using only MERCHANT_ORIGIN and WORKSPACE. The /v1 routes remain
disabled until MERCHANT_INVOCATION_AUTHORITY contains a JSON object with
Issuer, JWKS (public invocation keys), Binding (the exact approved toolbind
identifier) and Tool (`tool://re8ch/merchant-a` or `tool://re8ch/merchant-b`).
Each action requires a separate signed invocation, exact origin, active and
owner organization re8ch, pinned subject, and one action-specific scope.
