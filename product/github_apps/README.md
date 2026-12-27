# GitHub App distribution

| Role | Authority |
| --- | --- |
| Metal vendor | Supplies equipment and cluster capacity. The operator's GitOps repository declares installations on that cluster. |
| App owner | Publishes [the App catalog](catalog.json) and manages GitHub registration. |
| Product repository | Contains 8i source and releases. |
| Consumer | Installs the App and controls repository access, identity and GitOps policy. |

One cluster can host multiple consumers. The App owner may independently
enroll as a consumer. Hosting, App ownership and installation confer no
implicit access to each other's resources.

Consumers [install 8i-Agent](https://github.com/apps/8i-agent/installations/new)
on selected repositories. Run `python product/github_apps/inspect_consumer.py ORGANIZATION`
with an authorized GitHub CLI session to compare live permissions and events.
The issues field reports the actual installation grant. The catalog accepts
both the current registration and the previous read-only grant while existing
installations review the upgrade. Require write explicitly before commenting.
The command exits nonzero for absent, suspended or divergent installations
and API errors. The previous vendor field is now app_owner. An empty events
list means no webhook subscriptions.

## Optional consumer identity integration

Keep each [Binding](consumer_policy.py) in the consumer's private configuration.
Select it server-side from the authenticated installation context. Keep the
metal vendor repository and credentials out of this policy. Do not commit
inspection output or identity data to this public repository.

The read interface accepts a trusted identity adapter, GitHub grant check and
policy evaluator. An IdP adapter must verify issuer, signature, audience,
lifetime and membership, mapping a stable subject into the configured tenant.
A dedicated issuer or a shared broker with tenant isolation can implement it.
A group name alone cannot establish membership.

Resolve the policy from the consumer-approved repository ID, commit and path.
Check the exact target repository ID, commit and path for every read. Pass only
that file's contents to the agent. Never hand out an installation credential.
Deny on missing bindings, stale grants, adapter errors or unavailable policy.
This interface does not activate a runtime integration, grant write access or
authorize cluster delivery.

[read_file](consumer_read.py) checks live read permission for both policy and
target. Supply a trusted Services implementation. The policy is a version 1
JSON object with default set to deny and a read array. Each entry pins
repository_id, revision, path and sha256 of the raw file. Duplicate entries
and unknown fields are rejected. Treat every exception as a denied read.

## Hosted issue trigger

GitHub installation is self-service. Hosted binding still requires provisioning.
An organization administrator must separately approve a private binding in
the chosen vendor deployment. Verify the installation and selected repositories
with the App API and bind the administrator's verified IdP organization to
immutable GitHub IDs. Never accept an installation callback parameter or an
organization name as proof. Disable the binding on revocation.

Run the packaged worker with `/github-issue serve` behind HTTPS on
`POST /github/issues` (port 8081). Enable the App's Issues subscription only
after provisioning. Use a separate worker per binding. Provide these inputs
outside the sandbox and public Git:

- EIGHTI_HOOK_BINDING holds a private file path. Its JSON contains Policy
  (the CLI policy), SenderID (approved human GitHub ID), Label and Comment.
  Pin CommentSHA256 to the exact approved response. No model output is executed.
- EIGHTI_HOOK_SECRET_FILE and EIGHTI_APP_SIGNING_FILE reference the App
  webhook secret (at least 32 bytes, no trailing newline) and signing key.
- EIGHTI_WORKLOAD_TOKEN_FILE references a rotating delegated workload JWT.
  Configure EIGHTI_OIDC_AUDIENCE, EIGHTI_OIDC_ISSUER and HTTPS
  EIGHTI_WORKLOAD_RESOLVER. The resolver receives a bearer-authenticated
  POST with an empty JSON object. Set EIGHTI_WORKLOAD_RESOLVER_FORMAT to
  `biziops` for my_tenant_runtime_contexts (exactly one active organization
  on a dedicated Agent account) or `principal` for a resolver returning
  subject, organization and role for an active delegation. Require the bound subject and an operator or
  admin role. Never substitute a user's session or vendor runtime tenant.
- Files must be regular, worker-owned and private. Rotate by atomic replacement.
  EIGHTI_RECEIPT_DIR must be an absolute private persistent directory shared
  by replicas with atomic exclusive creation.

Apply the configured label to the approved open issue. Verify a nonempty
receipt against the live bot comment. HTTP 204 also covers ignored events.
On 503 inspect the receipt before redelivery. An empty claim indicates an
uncertain write. Reconcile against GitHub before clearing it. A successful
claim suppresses further writes for the same installation, repo, issue and
response digest. This is a single approved acknowledgement, not a task queue.

## Individual Agent Apps

8iops owns the ordinary, cross-organization [Pulsar](https://github.com/apps/pulsar-of-8i)
and [Redshift](https://github.com/apps/redshift-of-8i) registrations. An enterprise
owns its installer. Only the installer needs enterprise organization installations
write access. Registration and installation are distinct. The installer cannot
mint new registrations through the organization installations API.

Call [transition](installer.py) from a trusted worker after validating the
consumer grant. Never construct Grant directly from an agent or webhook.
For a standalone organization each join or leave returns an owner action link.
Confirm the organization, App and repository selection after owner action.
For an enrolled enterprise use its installation token and an approved
organization ID, App client ID, repository list and permission ceiling.
Serialize changes per installation. Never infer enrollment from billing plan.

GitHub can approve pending upgrades on repeated installation requests.
An existing installation is inspected without posting again. A new installation
uses the current registration permissions. If those exceed the approved ceiling,
the worker rejects it. An older read-only installation cannot automatically
rejoin under a write-enabled registration with the same ceiling. Verify selected
repositories independently before issuing any workload access. On removal,
revoke workload access first and pin the installation ID from the grant.

## Discover before installing

An authorized organization administrator can run
`python -m product.github_apps.discover ORGANIZATION` to inspect candidate
event sources and tools. This optional inventory needs no agent credentials
or repository files. A new customer can skip it and install just 8i-Agent.
Keep the output private. No customer-specific app name is required.

Subscriptions alone do not prove delivery. Before enabling a provider, bind
its immutable App and installation IDs to the consumer, verify repository
scope and delegated access, then test the specific operation and receipt.
Preserve the actual bot actor. A shared event source never supplies a personal
Agent identity. Do not redirect a provider webhook or widen repository access.

## Bootstrap and compare DevOps permissions

Run `python -m product.github_apps.capabilities --agent Example` to generate
a new role Bot registration request. The default includes write access to
Issues, Discussions, Contents, Pull requests, Actions, Pages, Packages,
Environments and organization Projects. Projects can affect the organization
beyond selected repositories. Contents includes releases and merge operations.
Registration does not establish a signing key, an installation or an IdP grant.

Run `python -m product.github_apps.capabilities` to print the portable role
profiles. Compare an existing organization with
`python -m product.github_apps.capabilities ORG --prefix PROVIDER`. The report
recognizes provider names for review, lists candidate installations and shows
additive permission differences. It does not apply changes, copy credentials,
replace webhooks or accept pending upgrades. Keep customer reports private.
A matching profile cannot prove repository selection, signer availability,
policy approval or successful execution.

For a new enterprise join pass the separately approved extra permission
pairs in Grant.approved_permissions. Omission preserves the Issues-only ceiling
and rejects a broader registration. Verify the actual App and installation IDs
before activation. Legacy grants remain explicitly distinguishable from current
profiles. Keep the enterprise installer separate from execution.

Delivery owns decisions for merge, publish and reconcile. Security owns ruleset
decisions. Governance can supply named environment and ruleset routes when the
operation requires Administration write. Never expose that token to an Agent.
These routes only construct requests. Validate policy, body and immutable target
before dispatch through an authorized provider. Verify Wiki Git access and
package registry workflows separately. No repository deletion route exists.

### Role Bot extensions and repository updates

Role registrations also request write access to repository Agent tasks, Agent
variables, artifact metadata, attestations, checks, code quality, commit statuses,
deployments, merge queues and Actions variables. Issue Fields and Issue Types
are organization-wide writes. Members is read-only. The template excludes
workflow file edits, administrative grants and secret management.

Only the enterprise installer requests Enterprise organization installation
repositories write alongside installation management. A trusted worker can
call `transition(grant, "repositories", api, installation_id, previous=before,
desired=after)` with approved repository name-to-ID maps. Serialize operations
per installation. The desired names must match the grant. Existing selected
access is checked before modification. The worker removes stale repositories
first and reads back each change. For a partial failure, re-read live scope
and reconcile against a fresh authorized snapshot. To remove the installation
use leave. Standalone customers receive an owner action link instead.

## Centurion repository access

Only the isolated userhub-tools container receives the sealed
8i-agent Environment binding via each per-agent login Secret. GITHUB_APP_SIGNING_PEM must belong
to the 8i-agent App. GITHUB_APP_ORG_IDS is a comma-separated list of approved
numeric organization IDs for this fleet. Each allowed organization grants this
fleet access to every repository selected for that installation. The enterprise
installer and individual agent signers are separate and cannot replace this
credential. Missing configuration leaves GitHub operations unavailable.

Run `8i-github list` for live installation discovery. The broker scans up
to three organizations at a time and returns repositories sorted by name.
Missing or suspended bindings, API errors and failed token revocations fail
the listing. A failed scan must never replace the last successful inventory.
The client timeout is 240 seconds for listing and 90 seconds for a single
repository. Allow 270 seconds for the daily scan's list subprocess.

The invocation
8i-github OWNER/REPO git clone https://github.com/OWNER/REPO.git or
8i-github OWNER/REPO gh issue list requests a short-lived read token for one
repository. Add --write before OWNER/REPO for an authorized mutation. The
invoked process and its descendants can access that token until expiry.
