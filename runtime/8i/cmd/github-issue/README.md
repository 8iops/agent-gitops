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
