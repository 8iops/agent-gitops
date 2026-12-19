# Shared remote tool procedures

Use this navigation when an AgentTown task needs a remote development machine,
an audited SSH target, or a network provider. It records procedures, not access
grants, current reachability, or a connection inventory. Start with
[RE8CH tool discovery](RE8CH-TOOLS.md) and the task's owning source instructions.

## Select and verify the execution identity

Discover the current organization and its published capabilities. Organization
selection is account-wide: coordinate a change with concurrent operators.
Each agent uses its own identity and session. Organization membership alone
does not prove tool discovery, provider readiness or permission to deploy.

Obtain target names from the live broker inventory. Verify the selected machine
with bounded, read-only identity and operating-system metadata before running a
task. Match that observation to the reviewed target; similar names or an
existing local CLI configuration are insufficient. Record the tool operation's
audit reference and result in the task evidence.

## Reuse the audited SSH broker

When exposed in the current catalog, use `ssh_broker_targets_list` to discover
the Ready binding's targets and inspect the live schema of
`platform_node_ssh_exec`. Send bounded argument arrays to the exact selected
target. Keep separate tasks in separate workspaces, with bounded timeouts and
resource leases where they share mutable state.

Classify failures before changing anything:

- Connection or route failure: verify the declared target, broker provider and
  the network owner's read-only route observations.
- SSH authentication failure: inspect the declared user and credential custody;
  do not assume a NAT or routing change is needed.
- Missing executable or package: identify the owning project's declared runtime
  or test dependencies and repair the reviewed execution environment.
- Missing authorization: identify the exact capability, installation binding or
  deployment prerequisite. Do not borrow another agent's credential.

A broker target declaration is not a successful SSH login. Preserve unknown
outcomes and inspect retained receipts before retrying a mutation. A lost
connection is not proof that the command never ran.

## Network and MikroTik navigation

Use the current network product's published capabilities and reviewed provider
binding. Observe declared routes, address mappings and forwarding rules before
diagnosing a jump path. A comment, address entry or source-NAT rule does not prove
an SSH destination, destination-NAT mapping, or working authentication.

Do not guess a private address, scan a subnet, try unrelated usernames, change
NAT to address an authentication failure, or copy router credentials to agents.
Network desired-state changes remain with the owning network repository and
its reviewed delivery contract.

## Control Other Devices

Check the connected-host/project metadata exposed to the current client. Use a
remote execution surface only when that specific device is available and its
identity is verified. Enrollment, a locally running desktop app, or a remote
control callback does not establish that the current chat can execute on a
different machine. Respect unavailable surfaces and control denials; do not
replace them with hidden UI automation or assume another chat's live sessions
are inherited.

## Credentials and concurrent tools

Keep provider credentials in their approved write-only broker or the remote
tool process that owns them. Agents receive identity-scoped capabilities or
short-lived sessions. Keep model execution separate from scheduler and broker
credentials; do not place administrator, GitHub publication or cloud credentials
in a model's shell environment.

Discover the actual CLI account, project and permissions before using existing
`gh`, cloud or observability configurations. An executable or configuration file
does not prove the intended account is active. Credentials from another product
or customer are not substitutes. Bound shared quotas and use isolated working
directories so concurrent agents do not overwrite login state, source trees or
task checkpoints.

Shared documentation, Issues, Discussions and model prompts must contain only
sanitized connection references, procedures and acceptance evidence. Never
include passwords, private keys, bearer tokens, decrypted files or raw topology.
Store changing reachability, exact target mappings and private diagnostics in
the approved task evidence store, not in this public repository.

## Test, deliver and read back

SSH and remote-device access are execution tools, not alternative cluster
writers. Follow the owning repository's signed PR, CI and bounded release path.
Use a separately reviewed invitation and handoff only where the customer-native
boundary explicitly allows it. Never fix missing deployment permission with
generic administrator apply, an unrelated kubeconfig or a second controller.

Keep source changes, tests, deployed identity and real consumer verification as
separate evidence. Frontend changes require the local frontend and Chrome
interaction checks before publication. For remote Agents, verify task receipt,
actual model/tool use, result persistence, and recovery after interruption;
process liveness or HTTP 200 is not task completion.
