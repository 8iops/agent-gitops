# Private managed event listener

The 8i runtime image includes `/managed-event`. Its normal entry point remains
`/eighti`. Select the private binary explicitly in a separately reviewed customer
installation. It serves only POST /internal/managed-agent-event over a Unix
socket. Do not create a Service, public route or legacy tenant-api alias.

All settings below use the `EIGHTI_MANAGED_` prefix and are required.

| Setting | Contract |
| --- | --- |
| ENABLED | Exactly `true` |
| ISSUER | HTTPS workload-only OIDC issuer with discovery and trusted signing keys |
| AUDIENCE | `eighti-managed-event` |
| RESOLVER | Customer HTTPS identity RPC accepting the verified bearer and returning one active tenant membership |
| TENANT, NAMESPACE | One customer and the approved Kubernetes worker namespace |
| STATE | Dedicated durable directory for authorization snapshots and submission fences |
| LISTEN | Absolute path of a fresh consumer socket in a private run directory |
| PROVIDER | Absolute path of the existing private execution provider socket in a separate directory |

Use distinct mounts owned by the service UID (65532 in the image), directories
0700 and sockets 0600. Give the caller only the listener mount, never the
provider or state mounts. Start the executor first. Use a fresh run directory
after an unclean exit. Never discard durable state when replacing a listener.

The worker must send a short-lived audience-bound service account bearer with
subject `system:serviceaccount:<namespace>:<name>` and active operator membership.
The resolver must validate current workload membership and revocation. The
subject must equal the worker in the independently projected authority.
No human login, shared service key or caller-provided target is accepted.
Use a dedicated credential audience and worker identity for each installation.

Before activation, the trusted customer projector must call
`LocalManagedBackend.Project` for verified grant, inventory, queue claim,
session and budget data. It must reconcile renewals and revocation under CAS.
The provider receives the managed dispatch over its Unix socket and must
recheck the grant and expiry before acting, deduplicate, and return bound
receipts. The listener never grants access or issues tokens. Existing network
pumps require a private socket client and matching identity before cutover.

Verify denied human and cross-tenant calls, a genuine worker read, duplicate
submission recovery and revocation on the target before enabling delivery.
Only one consumer may own each channel. To stop, drain the worker, preserve
state for reconciliation and withdraw the private listener installation.

## Tenant grant enforcement

Use `/managed-event tenant-worker` for ordinary tenant Agents. It requires
`EIGHTI_MANAGED_PERMIT_SOCKET` in a separate private directory. The original
no-argument mode remains available for existing independent installations.
The tenant worker checks the live permit before dispatch and again before
returning a receipt. An expired or revoked grant denies further reads.
The execution provider still checks the grant when it acts.

Run `/managed-event permit-provider` separately in the Identity trust boundary.
Give it the same tenant and permit socket settings. Share only this mode 0600
Unix socket via a mode 0700 directory owned by the same service UID. Configure
`EIGHTI_PERMIT_ORIGIN` as the approved HTTPS Identity origin and
`EIGHTI_PERMIT_CREDENTIAL_FILE` as the provider's private regular bearer file
in another mode 0700 directory. The provider reads that file on each check.
Never mount it into the worker, execution provider or guest. Only this
provider calls POST /identity/rest/v1/rpc/tenant_agent_session_permit.
It requires the existing Identity authorization migration and an independent
owner grant bound to a live sealed session. It cannot grant or renew access.

## Unattended recovery

The customer projector owns a durable record per tenant and agent. The record
contains a monotonically increasing generation, current runtime UID and sandbox,
provider operation reference, boot epoch, lease and last confirmed event.
Serialize transitions with a compare-and-swap on that generation. Persist the
operation key before any external write. On an uncertain response read the
existing operation or receipt first. Never use the queue worker to publish
presence. Keep every step below scoped to one pilot until the recovery exercise
passes.

1. On provider restart, lease loss or a stale guest heartbeat, stop new claims.
   Read tenant inventory and Cube independently. Match the immutable UID, exact
   provider ID, owner and restricted network. Unknown or conflicting inventory
   blocks recovery. For a paused guest inspect existing resume operations first.
   Resume the same checkpoint only once per authorized intent. Preserve a failed
   checkpoint and prevent parallel resume callers. For running guests check the
   guest agent and boot epoch before attempting repair. Keep the provider TTL
   separate from the session lease and renew through the service owner before
   expiry. Recheck the effective deadline.
2. For replacement, stage an isolated restricted instance. Drain the old
   consumer, invalidate its queue lease, revoke the old session, model key and
   endpoint grants, and require denial receipts. Freeze the handoff on missing
   evidence. Preserve files and checkpoint. Move the exclusive owner to the
   next generation by CAS. A resumed stale guest cannot obtain a current
   session, submit work, renew endpoints or publish heartbeats. Rollback uses a
   new generation after fencing the failed candidate.
3. Verify mailbox ownership, tenant membership and model entitlement at the
   source. Under the provider installation lease, independently project
   authority. Use the [signed installer](../../../operations/agent-town/guest-install/README.md)
   with the exact attested archive. For an interrupted installation inspect
   placement before any retry. No model, mailbox or session secret travels in
   the archive. Verify existing installations against their approved revision.
4. The identity owner must support an explicit tenant-scoped managed grant.
   Bind user, generation, UID, sandbox, authorization and session. Require a
   negative admin-access probe and a positive own-session probe. The guest
   tenant-only flag alone cannot change server-side admission. The gateway
   issues a revocable per-agent key charged to the shared pool. Verify the
   selected Responses route and enforce the earliest grant, budget, session and
   network deadline. Renew before expiry and read back the new leases.
5. Start the supervised launcher on guest boot. Read its private status over
   the authenticated provider path. Require all three children running and a
   fresh successful App Server RPC. A guest publisher must send sequence, boot
   and generation over its authenticated session. The receiver validates the
   current owner and live provider, rejects replay, stamps receipt time, and
   expires presence on silence. A provider stop invalidates presence immediately.
   Idle time is allowed. No inference is required to keep a heartbeat alive.
6. Allow the pilot to choose a bounded real task from its authorized sources.
   Record the worker claim and immutable submission snapshot. Correlate the
   gateway request with that event and the same guest session. Verify the
   completed provider receipt and independently check the output at the source.
   For rate limits honor Retry-After with jitter. Never repeat an ambiguous
   submission. Inspect status or reconcile the original event first.

### Private evidence check

Run `/managed-event --check-recovery` with one JSON object on stdin from the
trusted projector. The input schema is [RecoveryEvidence](../../recovery.go).
This offline diagnostic opens no listener and performs no writes. It checks
consistency only. It cannot authenticate supplied JSON or authorize rollout.
Do not expose the input or accept it from a task. Keep secrets out of all
fields. Exit 2 means invalid input, 1 prints the first missing step, and 0
means the supplied pilot evidence is internally consistent.

Use current inventory and fencing records. Bind Guest to a verified installation
and the current identity owner. Supply the last two distinct guest probes and
their directory acknowledgements in order, within 90 seconds of evaluation.
Use synchronized UTC clocks. Supply the original authenticated Worker and
Authority at claim time, the gateway's actual request ID and result, and the
provider receipt in Turn. Evaluate promptly before any admission lease expires.
An expired snapshot blocks promotion and never triggers task replay.

Repeat acceptance after a controlled restart with a new boot epoch. Require
offline observation during interruption, automatic recovery without manual
credential insertion, a renewed lease, denial for the retired owner, and
exactly one result per task. Compare the two independently verified runs
before expanding one guest at a time. Stop expansion on any failed check.
Keep the original pilot healthy while rolling back a failed candidate.

Use `/managed-event --check-restart` with a private `RecoveryExercise` for the
two-run comparison. The baseline must have passed at BeforeCheckedAt. The new
boot must follow the observed outage, with renewal confirmed before both new
beats. Both runs must belong to the same agent, use distinct events and
gateway request IDs, and have independently confirmed unique task results.
Exit 0 reports consistent exercise evidence only. Enrollment and rollout stay
with the authenticated customer owner.

### Retained managed administrator

Use a separate installation policy for a managed administrator. Retain the
account, mailbox and role. Do not run the tenant enrollment or tenant channel
provisioner for this principal. Keep the customer runtime and privileged
organization distinct. The normal tenant permit listener stays tenant-only.
These diagnostics do not enable admin execution through that listener.

* For the same sandbox, compare the independent owner decision and sealed
  custody with the current inventory. An uncertain original login is a recovery
  of that request, never a second login. Refresh the session only under the
  original unexpired owner grant. Its issue time, owner, target and standing
  deadline are immutable. Require an increasing authorization version.
* For a replacement, freeze claims and fence the old owner. Keep old target
  records available for revocation until the identity service has confirmed
  known sessions closed and the revoked version fenced. Require model key,
  network and work lease denial as well. If private cleanup is inconclusive,
  leave the new guest unprivileged. Switch the independently reviewed identity,
  custody and network target references under the customer change process.
  Use a fresh owner authorization and new session. Never transplant a sealed
  session or replay a previously issued plan against a new UID.
* Check the actual guest administrator decision at the authenticated Identity
  endpoint. Recheck after boot and before privileged work. The standing grant
  is bounded to 24 hours. A service worker cannot issue its successor. On
  expiry drain, revoke, stop admission and report the missing owner decision.
  A durable unattended renewal mandate requires independent owner review.
* The existing tenant-only Centurion installer and boot hook cannot be reused
  as an administrator bootstrap. A separate signed profile must verify an
  independent managed-admin authority and live admission before enabling the
  private relays. Never infer this profile from an agent name or task.

Run `/managed-event --check-admin-recovery` and `--check-admin-restart` on
the same private input shapes with [AdminRecoveryProof](../../recovery_admin.go)
for each snapshot. Project the exact live Identity response together with the
verified owner, sealed custody and previous revocation receipts. Compare
Inventory.InstanceGeneration with the custody runtime generation for that UID.
Target.Generation is the monotonic execution owner epoch across replacements.
The two counters are independent. The diagnostic cannot approve a grant.
