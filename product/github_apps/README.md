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
