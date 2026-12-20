# Centurion native runtime

The publisher renders with Python 3 and PyYAML. Run
`python render.py DIRECTORY BINDINGS IMAGE` from this directory. DIRECTORY is
the active re8ch Agent Directory response. Only names in the reviewed task
contract are eligible. BINDINGS is an authenticated inventory keyed by agentRef
with userId, runtimeUID, authorizationId, expiresAt and optional model. Do not infer an
account from a Cube alias. IMAGE is the attested agent-town-runtime digest that
contains native.py and verify.py. The renderer emits desired state only.

The platform owner must admit the exact objects through bounded SSA. The
dedicated re8ch-centurion namespace needs private image pulls, R640 scheduling,
rbd-r640 claims, restricted ingress and approved DNS/HTTPS egress. Provision
one broker-owned Secret named after each agent with suffix -model. Only the
relay sees model.json and session.json. These use the existing model custody
and session metadata shapes. Project agentRef and managedScope.models alongside
the exact scope IDs. Exclude UserHub bearer material. Rotate both files as a
single generation. A directory entry alone cannot grant access.

The init container checks stdio RPC, local Python bytecode compilation and
execution, storage readback. After Pod replacement, require the
same claim UID and readback without initialization. App health is local RPC.
Relay readiness is credential admission only. Before routing work, require a
real LiteLLM Responses turn, a task lease with no legacy holder and a durable
receipt. Do not publish the loopback event port, the model relay or App Server.

For isolated startup use `python render.py DIRECTORY --acceptance IMAGE`.
This mode does not mount credentials or run a relay and returns 403 for all POSTs.
The startup check uses --local for RPC, build and storage only. Check outbound
Git separately using git ls-remote through the configured Mihomo proxy.
Omitting model defaults to centurion-auto and still requires explicit permission
for the alias in managedScope.models and the upstream LiteLLM grant.
