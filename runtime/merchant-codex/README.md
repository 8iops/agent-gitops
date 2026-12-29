# Private Merchant Codex client

This is a standalone profile for the single approved re8ch Portal owner. It
does not install into the shared Codex service, change Centurion or create a
network listener for remote RPC. The existing [Portal](../8i/cmd/merchant-portal)
checks the signed-in subject, active re8ch membership and admin role on every
MCP request. Its human-only Chrome guest stays outside the tool registry.

## Deployment contract

- Use a dedicated non-root Linux user and pod with an isolated network
  namespace, a private persistent home at `/var/lib/re8ch-merchant-owner` and
  its own unlocked Secret Service. Both home and `.codex` must be owner-only
  directories. Never share the session bus, keyring or profile with another
  account, the agent shell or the operator desktop. Do not mount a service
  account token. Run the agent shell in a separate sandbox without those mounts.
- Use the [reviewed Codex CLI](../agent-town/official-cli.json) and Python
  3.11+ and `/usr/bin/busctl`. Run a private session bus at
  `unix:path=/run/user/<uid>/bus` in an owner-only runtime directory. Start
  Secret Service before the client. The startup probe checks registration only,
  so verify unlock and persistence separately. Install this directory read-only at `/opt/merchant-codex`. Mount
  the same `config.toml` read-only with mode 0444 in the private `.codex`.
  Permit HTTPS to the reviewed merchant Portal and PG Identity through
  Pillars. This profile does not configure model inference or its credentials.
- Keep stdio exclusively connected to the authenticated owner's trusted
  application. Never expose raw App Server RPC to shared clients. The tool
  allowlist controls model discovery. Server-side Portal checks remain essential.

## Authorize and verify

Use the owner's private, unrecorded terminal in the cloud. Run
`python3 -I /opt/merchant-codex/owner.py login` and open the authorization
link in a private browser with access to the same loopback namespace.
Alternatively use an owner-only loopback tunnel for port 17747. Do not publish
this port or send any redirect URL through chat. The [App Server](https://learn.chatgpt.com/docs/app-server)
registers a client dynamically, receives its callback at the generated
loopback path, validates state and PKCE and uses its private system keyring.
The helper displays the authorization link only on the controlling terminal.
It never handles callback parameters or bearer credentials. Cancel on the
wrong identity or organization. Stop if the secret service is unavailable.

After login, launch `python3 -I /opt/merchant-codex/owner.py serve` from
the owner application. Initialize the stdio client and request
`mcpServerStatus/list` with `serverName` set to `merchant`. Require successful
OAuth and discovery of the three configured read tools. Follow the
[consumer check](../../plugins/re8ch-merchant/skills/merchant-status/SKILL.md)
on one authorized workspace. Repeat after a restart before claiming durability.
An OAuth completion event alone cannot verify account access or Stagehand.

On removal, stop the private process and revoke the dedicated connection
in PG Identity. Leave shared services and browser profiles untouched.
