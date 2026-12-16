# Owner-directed mention delivery

Use delivery.py once for one approved recipient in the existing trusted
provider. There is no polling loop. A manual assignment refers to the
approved comment URL. Its source number is null so the enterprise Issue
continues to have exactly one independently managed task. The assignment
event and task keys are stable across retries and grant renewals.

The customer must first verify that the registered agent and its dedicated
enabled channel have the same reference, are both owned by re8ch, and
are bound to the current sealed user and runtime. Only an installation
operator may project /run/8i-mention/assignment.json as an owned 0600 regular
file inside an owned 0700 directory. Supply the original approved binding
from the private installation reader, providerSandboxId, authorizationId,
commentId, bodySHA256 of the exact UTF-8 comment, issuedAt and expiresAt
in RFC3339. Keep issuedAt unchanged across retries. Never build this file
from a webhook or guest request.

Run python3 -I delivery.py for a non-writing check against the real local
installation reader. Add --apply only in the trusted publisher with its
existing IDENTITY_SERVICE_KEY. The publisher checks its Agent bulletin,
the current tenant permit and approval before calling the same publication
RPC used by existing Agent channels. Do not give the key to a guest.
If the response is lost, inspect the original task before replaying the
unchanged assignment. Publication does not prove a claim or completion.
No mail, public response or presence record is written by this command.
