# GitHub App distribution

Roles are independent and may overlap.

| Role | Scope |
| --- | --- |
| Vendor | The organization that owns the GitHub App and publishes its catalog |
| Product repository | 8i source and releases, identified by `product_repository` |
| Metal cluster GitOps repository | The cluster operator's desired state for installing 8i on its infrastructure |
| Consumer | Any GitHub organization that installs the App, including the vendor itself |

A cluster hosting 8i can serve multiple consuming organizations. Selecting the
cluster GitOps repository for App access grants no cluster delivery rights.
A consumer may select other repositories without supplying infrastructure.
The inspection command reports GitHub installation state only. It never infers
cluster ownership or a tenant from the selected repository.

The vendor publishes [the catalog](vendor.json) and owns the App registration.
Each consumer organization [installs 8i-Agent](https://github.com/apps/8i-agent/installations/new)
on selected repositories and can suspend, reconfigure or remove its own installation.
Keep installation IDs, repository selections, tenant mappings and billing records
in the consumer's private configuration. Do not commit inspection output.

Run `python product/github_apps/inspect_consumer.py ORGANIZATION` with a GitHub CLI
session authorized to list that organization's installations. The read-only
check compares registration and installation permissions and subscriptions.
It exits nonzero for missing, suspended or divergent installations and API errors.

An installation does not imply repository access for a task. Require a live
installation and repository grant before execution. A tenant binding must match
the App, organization and installation IDs. Cluster access and reporting opt-in
are independent. An empty event list means no webhook subscriptions.
