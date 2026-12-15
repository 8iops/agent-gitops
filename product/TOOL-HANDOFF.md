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
