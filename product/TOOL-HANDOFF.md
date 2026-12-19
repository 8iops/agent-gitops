# Agent tool handoff HOT CHECK

Run `python3 -m product.check_handoff trusted_adapter` from the checkout.
Supply an operator-owned Python module with a `sessions()` context manager
yielding Courier, an independent reviewer, Scout and a run fixture factory.
Keep credentials inside each session. Configure bounded network timeouts.
Never substitute an operator token for a missing guest session.

Each adapter must bind `identity()` to verified subject, session, organization
and agent claims. Provide complete `tools()` discovery and `call(name,args)`.
Dispatch cached calls directly to the authenticated MCP server even when
the local list is empty. Raise `product.tool_handoff.InvocationDenied` only for
a server-confirmed revoked or unauthorized call for this tool. Propagate
timeouts, transport errors and ambiguous responses separately.

The operator fixture binds a generated name to a reviewed echo backend,
immutable revision and audience. Implement `payload`, `accept`, `withdrawable`
and `cleaned` using the installation's Catalog registration schema. Verify
ownership, revision and state at each transition. Reconcile lost responses
before cleanup. The hook must not submit credentials or arbitrary SQL.

A pre-existing Scout session must discover the name within five seconds of
activation acknowledgement and echo a new nonce with the expected revision.
After withdrawal, the cached call must be denied before refreshing the list
and again after removal. Removal has a separate five-second limit.
No outcome from offline tests is a live receipt.

## Catalog public v1 register

Use a dedicated pre-provisioned echo server that accepts the generated
tool name, echoes the exact nonce and returns its active revision reference.
The fixture factory for a session adapter can be configured with
`functools.partial(EchoRegistration, slug=slug, server=server_ref, number=next_number, previous=prior_revision)`
from `product.catalog_fixture`. Obtain the next revision number and previous
revision from the trusted installation. Never target a shared production
server. Withdrawal does not restore an earlier active revision.

Courier calls register and validate. The independent reviewer approves,
publishes, activates and withdraws. Scout remains on its original session.
Courier verifies inactive status after removal. The fixture validates
server, registration, revision and state receipts and rejects a replay.
Reconcile an ambiguous registration by its operation key before retrying.
Legacy fixtures without single_step retain submit and request.

## Public HTTPS adapter

Run `python3 -m product.check_handoff product.public_handoff` with a private
stdin pipe from the caller's credential broker. Never supply secrets in
arguments, logs, committed examples or shell history. The JSON input contains
`courier`, `reviewer`, `scout`, `binding` and optional public `apiKey`.
Each caller object supplies an expected UUID `subject`, `identityToken` for
the user endpoint and a separately authorized `pluginToken` for MCP.
Courier and reviewer must also explicitly supply `commerceToken` equal to
their identity bearer authorized for Commerce. Scout omits it. The binding
object supplies slug, server, number and optional previous as described above.

The adapter sends only HTTPS requests to the fixed identity, tenant Plugin
and Commerce origins without redirects or credential forwarding. It requires
a GoTrue JWT subject accepted by the Plugin, verified user readback, the
active re8ch organization and distinct persistent MCP sessions. Courier, Host (reviewer) and
Scout each require a single matching ready workload collaboration binding.
An opaque unbound token, expired session, partial connection list, unexpected
response or ambiguous denial fails the run. Cached denial requires JSON-RPC
error data with the exact tool name in tool and revoked or unauthorized in
reason. Real authorization and a reviewed echo service are prerequisites.

Before every Commerce call, the adapter reads the public catalog context
using the Commerce bearer. The expected subject must have exactly one active
owner or admin membership for the selected re8ch tenant. No context switch
is attempted. A mismatch blocks even cleanup, requiring operator reconciliation.
