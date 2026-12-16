# 8i Issue worker

Run this command inside a trusted worker with an isolated service account.
Never give an agent shell access to the worker, its process environment,
stdin or files. This command uses the existing 8i OIDC issuer, audience and
organization resolver settings. The runtime must supply a current session
through a private stdin JSON stream with Bearer and optional Comment fields.
Do not place the session in task payloads, arguments, Git or evidence.

EIGHTI_ISSUE_POLICY points to a worker-owned private JSON file with Tenant,
Subject, Owner, Repo, OrganizationID, InstallationID, RepositoryID, IssueID,
Number and optional CommentSHA256. Subject is the verified IdP subject.
IssueID is the immutable GitHub issue ID. The worker must load this policy
from reviewed consumer configuration outside the agent sandbox. The file
assessment policy grants no issue permissions.

EIGHTI_APP_SIGNING_FILE points to the separately protected 8i-Agent RSA
signing projection. Both files must be owned by the worker and inaccessible
to group and others. GitHub issues a single-repository installation token.
The worker attempts revocation on exit and never uses personal GitHub auth.

Reads return issue metadata. A comment additionally requires operator or
admin membership, the exact approved UTF-8 body digest, an open issue and
Issues write on that installation. Check the receipt for the bot login and
comment ID. Do not retry a post automatically. If delivery is uncertain,
reconcile the GitHub thread first. No Discussion, Project or PR writes.

## Approved native handoff

Only the isolated host worker can invoke `github-issue role-reply`. Its private
stdin contains the current operator session in `Bearer` only. No guest or
webhook can submit a body or select a role through the generic writer.

For the [follow-up assignment](https://github.com/8iops/agent-gitops/issues/999#issuecomment-7775398842)
the worker must receive two immutable private projections from trusted
custody. Set `EIGHTI_PUMP_CHECKPOINT` to the final applied pump checkpoint and
`EIGHTI_TOOL_PROBE` to the original event tool-probe.json bytes. Do not
reserialize, accept agent-supplied files or reconstruct a missing proof.

`EIGHTI_ISSUE_POLICY` must hold a private roleApproval object. Its nested
`Policy` binds the re8ch approver, installation, role App and exact SHA-256 of
the reviewed UTF-8 handoff in role.go without a trailing newline. Pin
`UserID`, `RuntimeUID`, `AuthorizationID` and `TaskRef` from the approved
workload grant and task. Pin `MailProof` from the independently verified
prior unread challenge for that guest and `CheckpointSHA256` from the
trusted finalized checkpoint. Set a short RFC3339 `ExpiresAt`.

All invocations must share one durable, worker-owned 0700 directory
`/var/lib/8i/issue-999/7775398842` supporting exclusive creation and directory
fsync. Keep each per-role reservation permanently, including after a lost
response. Reconcile uncertain delivery against the thread. Never retry by
resetting or replacing the volume.
