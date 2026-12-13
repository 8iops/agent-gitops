# GitHub App distribution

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
