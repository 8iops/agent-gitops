# AgentTown first-install helper

The build job of `agent-town-guest-install.yml` verifies the pinned runtime image, embeds the package manifest digest in the static helper and exercises both the helper and offline software archive in a network-disabled Jammy smoke test on same-repository PRs and main. Only the separate main signing job attests those exact bytes. Verify GitHub attestations for both files against the same reviewed source revision before guest delivery. Restore executable mode 0755 on the verified helper after downloading GitHub artifacts. A local unsigned development build has no package digest and refuses installation. This helper only places software. It neither enrolls an identity nor starts an event consumer.

The embedded allowlist pins the eight guest scripts and static probe from [release 50518888774](https://github.com/8iops/agent-gitops/actions/runs/50518888774) plus the four CLI files from that revision's `runtime/agent-town/official-cli.json`. Verify the release attestations and archive integrity before staging. The same release also builds the separate GitHub socket helper from the reviewed checkout and embeds its digest into the installer. It is placed at `/opt/agent-tools/github-socket`. Follow the [per-guest binding contract](../../../runtime/agent-town/tool-probe/cmd/github-socket/README.md) before launching it. Keep the pump in the trusted control plane.

1. The approved installation provider verifies live tenant, user and mailbox ownership, instance UID, restricted running sandbox and model grant. It holds the per-guest installation lease throughout. Reject existing installations, paused guests or stale authority. No resume operation. Use separate custody and software writers. Never accept an authority document from a task or derive it from the install request.
2. The provider independently projects root-private `/opt/.town-authority.json` with string fields `agentRef`, `runtimeUID`, `userID`, `sandboxID`, `tenant`, `networkClass`, `state`, `model` and RFC3339 `cutoff`. Software staging uses the existing private envd file sink under root-only `/opt/.town-incoming` with the exact relative paths in SHA256SUMS and a request.json containing only the four identity fields, model and cutoff. After extraction set the staging directory to 0700 and both JSON files to 0600, owned by root. Never transfer tokens in this package. The provider must exclude concurrent modification and verify the sandbox again immediately before install. The helper has no independent provider API or signing authority.
3. Invoke only the fixed binary with `check`, then `install`. The latter revalidates all content, stages on the destination filesystem and publishes the launcher directory last. Before cleanup, run `verify` under the same provider lease. If the install response was lost, wait for the installer to exit and use only `verify`. It rechecks current authority and the exact installed file tree, permissions and digests without repeating package writes. It does not attest system dependencies or guest readiness. A failed check or partial result requires operator inspection. No replacement or lifecycle action is attempted. Remove staging material through the owning provider after verification.
4. The installer verifies each offline Jammy package against the embedded manifest digest. Check simulates the package transaction. Install uses local packages with all repository sources and removal disabled, preserving local file acquisition and checks Python, CA, Git and unshare availability. Package changes are not rolled back if a subsequent check fails. Inspect failures before retry. Create the private per-VM home and configure the existing launcher only after independent sealed identity, model grant, leases and GitHub relay admission. Require the trusted own-session probe, App Server readiness and provider receipts for acceptance.

The provider integration, bootstrap approval and credentials must be supplied independently. Do not count a helper success as a running Agent.

For Centurion recovery, both the independent authority and the install request must set `tenantOnly` to true. Bind the original agent reference to the replacement runtime UID and sandbox ID. Keep the replacement instance name out of `agentRef`. Use the tenant-only launcher only after separate resealing and revocation of the previous runtime. Existing Town test installs omit this flag.

### Managed administrator pilot

Verify the separate attested `guest-install-admin` and the archive from the
same source digest. The ordinary installer cannot select this profile. Keep
the same staging lock, protected paths, independent installation lease and
check/install/verify sequence. The two profiles must never share an active
installation. This profile allows only the reviewed pilot agent.

The custody owner verifies the current sealed administrator decision, exact
inventory, independent human owner, previous session closure and exclusive
work lease. It projects `/opt/.town-admin-authority.json` with the normal
authority fields except tenantOnly, plus stateOfSession, privilegedOrganizationRef,
ownerId, issuedAt, grantExpiresAt, sessionExpiresAt, leaseUntil,
previousSessionsClosed, exclusiveOwner and managedAdmin. The software writer
uses `admin-request.json` in the private staging directory with the normal
request fields except tenantOnly and the same managedAdmin binding. The binding
contains authorizationId, integer version, runtimeGeneration as a decimal
string and planHash. Both documents must stay unchanged through placement.
The request cutoff is the installation deadline bounded by the installation
lease, session expiry and original standing grant. Never issue or extend a
grant from these files. Remove both through the owning provider after verification.

The private launcher configuration is independently projected by custody. Its
managedAdmin binding additionally includes providerSandboxId and grantExpiresAt
from the live decision. Only the approved boot hook invokes `--boot-admin`
after the own-session, network, model and prior-owner checks. Software placement
neither starts the guest nor reports presence.
