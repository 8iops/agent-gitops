# Private GitHub installation reader

Run the 8i image with entrypoint `/github-issue guest-read` as the existing
UID 65532 in a dedicated host worker for each guest. Supply a private directory
`/run/8i-github` owned by that UID, mode 0700. The trusted installation owner
projects a mode 0600 `policy.json` there with these fields:

- `binding` matching the guest's `agentRef`, `runtimeUID`, `userId`,
  `appId` and `installationId`
- Numeric `organizationId`, `repositoryId` and `issueId` pinned to the
  GitHub objects for 8iops, agent-gitops and Issue 999
- `expiresAt` in RFC3339, bounded by the active customer grant

Point `EIGHTI_APP_SIGNING_FILE` at the worker's existing protected App signing
file outside the projection directory. Never project that file into the guest.
The host provisions only the worker's `github-installation.sock` channel
through the private guest transport to the root-owned 0600 guest relay socket
of the same name. The transport must preserve Host `installation` and isolate
each guest. No public service, inbound bearer or TCP listener is used.

Removing the private policy denies further reads. Switching identity requires
a new worker. A request verifies the selected App installation, narrows the
temporary token to one repository and issues read access, rechecks repository
and Issue identity and attempts token revocation before returning. No credential
is sent to the caller. Host-to-guest projection and actual provider access
require live acceptance separately.
