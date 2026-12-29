# Workload grant projection

The issuer resolves a verified workload identity in Biziops. The operator enrollment
selects which mailbox instances this custodian may reconcile. Enrollment alone
never creates an authorization. No credential is read from an operator input.

For each reviewed instance, derive the namespace, instance name, immutable UID,
tenant, subject, email and source Secret name from its existing service binding.
Keep the enrollment array outside Git. Run
`python3 operations/grant_projection/render.py <enrollment.json>` and preview
the returned objects through Re8ch Plugin. Apply the reviewed plan in order.
Never place a password or token in a ConfigMap or CLI argument.

The signed provider image reads its existing authority token mount on every run.
The job polls approval each minute. An empty decision removes this controller's
grant from the exact account. The native provider rotates any changed permission
set, preserves the mailbox and retires the predecessor credential. The resolver
receives a five-minute maximum lease after fresh JMAP capability checks and a
second authority check. An unavailable authority cannot renew a lease. A missing
projection denies calls. Existing grants from other controllers are never adopted.

To decommission, revoke the enrollment at Biziops first. Verify the grant removal
and native permission reduction before removing the target and its RBAC. Leave
the remaining accounts and resolver file intact. The code ConfigMap is immutable.
Changes to issuer decisions need no process or image rollouts.
