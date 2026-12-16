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
