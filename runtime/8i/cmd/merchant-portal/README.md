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
Agent calls require a bearer. Discover the supported operations with `tools/list`.
No browser storage, screenshots or page content enter MCP responses.

The image bundles noVNC locally via npm ci --ignore-scripts and npm run build.
Pillars must preserve HTTP/1.1 WebSocket upgrades and the binary subprotocol
on GET /operator/desktop?workspace=PLATFORM:ACCOUNT. The controller must
reject upgrades unless paused, close the desktop before resuming the agent
and expose only binary RFB to the portal over the existing mTLS connection.

## Human-only KubeVirt console

Keep the pilot disabled until the operator's dedicated VM is verified on
R640. Set `MERCHANT_KUBEVIRT_PILOT=true` to append `chrome:agent001` only
to the authenticated operator list. Leave MERCHANT_ACCOUNTS unchanged.
The fixed VMI is `re8ch-desktop/catalog-662f6c7993fb8e3fe5802b98`.
The same PG Identity owner, Origin, takeover lock, revocation, and session
deadline protect its binary RFB stream. Disconnect releases only the console.
MCP and batch tools have no pilot target.

Keep ServiceAccount automount off. Mount a read-only projected volume at
`/run/merchant-vnc` with a rotating API-audience serviceAccountToken named
`token` (600 seconds) and `ca.crt` from the namespace kube-root-ca.crt
ConfigMap, both readable by UID 65532. In re8ch-desktop grant the portal
ServiceAccount in re8ch-merchant only `get` on the resource
`virtualmachineinstances/vnc` in `subresources.kubevirt.io`, restricted
by resourceNames to the fixed VMI. No list, watch, console or VM update
permission is needed. Retire that grant before replacing the named guest.

Pillars must permit TLS to kubernetes.default.svc through the API service.
The backend negotiates plain.kubevirt.io over TLS with the API. Do not expose
guest sockets, forward user headers or record frames, keystrokes or tokens.

## Agent tools

[Operator examples](https://github.com/8iops/agent-gitops/wiki/Merchant-MCP) · [Discussion](https://github.com/orgs/8iops/discussions/1707) · [Deployment guide](https://github.com/re8ch/service-backend/wiki/Merchant-Workspaces)

| Tool | Inputs | Effect |
| --- | --- | --- |
| `merchant_list` | None | Lists configured workspace IDs. Use these exact IDs for subsequent calls. |
| `merchant_batch_status` | Optional `workspaces` | Observes all configured workspaces when omitted. An explicit list must be nonempty and unique. |
| `merchant_observe` | `workspace` | Reads the active page category, DOM readiness and health. |
| `merchant_focus_window` | Shared `workspace` | Restore the platform window and its selected tab. Create it when absent. |
| `merchant_home` | `workspace` | Open the selected platform homepage. |
| `merchant_open` | `workspace`, optional `page` | Omit `page` on shared accounts to focus the window. Supply `page` to open a fixed destination. All platforms support `home`. WED2C also supports `orders`, `share` and `store`. |

Shared windows may report numeric `windowId` and `tabCount`. Window IDs are transient diagnostics only. Always address a platform by its configured workspace ID. Taking control of a shared desktop pauses all its platform aliases.

[Batch results](batch.go) preserve request order under `structuredContent.workspaces`. The Portal shares three concurrent batch slots across callers, with a three-second probe deadline and a 24-second batch deadline. Each row describes one workspace, regardless of tab count. Check `status` first.

- `observed` includes page signals. Recheck after navigation because a destination may redirect.
- `skipped` means operator control or a busy controller. Preserve the lock.
- `timeout` and `unavailable` isolate failures. Continue with the remaining rows.

The [Stagehand classifier](../../../merchant-stagehand/health.mjs) returns `health` values of `network_error`, `challenge`, `login`, `loading`, `ready` or `unknown`. Missing or unsupported values fall back to `unknown`. Route login and verification to the operator. The DOM field `ready` can be `complete` even on an error page. A health value of `ready` is a page signal and cannot verify store identity or business permissions.

## Cloud consumer

The [private plugin](../../../../plugins/re8ch-merchant/) connects directly to
the HTTPS resource on the re8ch operator portal. Package the contents of that
directory with `plugin.json` at the archive root. Each client must authorize its
own PG Identity connection through OAuth discovery and PKCE. A client without
private plugin import can use the same remote MCP URL from `mcp.json`.
Keep the browser callback separate from the client authorization flow.

Run the packaged `merchant-status` skill after connection. Record discovery,
successful observation and manual takeover separately. The Go test
`TestMerchantCloudConsumer` uses the MCP SDK over TLS with a fixture identity
and controller. Only observation in a connected cloud session establishes
production acceptance.

### Codex owner sign-in

Enable `MERCHANT_CODEX_OWNER=true` only after verifying the dedicated ClusterIP
accepts TCP 5900 solely from the portal and runs RFB 3.8 with security type
None, clipboard disabled and no recording or shared directory. Transport on
this private hop is plaintext. The existing authenticated operator page then
offers `owner:codex` to the configured re8ch admin subject. Disconnect before
leaving the page. The display has no agent registry entry or new public route.

### Shared platform shortcuts

On the shared Meta A desktop in `re8ch-merchant`, `x:a` opens the X Articles
editor index, `linkedin:a` the LinkedIn feed and `threads:a` the Threads home.
The same account also supports `shopify:a`, `tiktokshop:a`, `etsy:a`, `walmart:a`,
`1688:a`, `pdd:a`, `pinterest:a`, `googlemerchant:a`, `googleads:a`, `ga4:a`,
`searchconsole:a`, `impact:a` and `awin:a`. Each window opens on demand.
These virtual labels share the desktop handoff lock and have no legacy slots.
Install the matching Stagehand image before the Portal image. Discover the
current workspace IDs with `merchant_list`. The portal checks each ID against
its live registry. Clients caching an older workspace enum must refresh their
tool definitions once after upgrading. Verify the newly listed IDs using
`merchant_observe` before changing focus.
Focus preserves an open draft. Neither focus nor navigation verifies the
signed-in account or publishes content.
