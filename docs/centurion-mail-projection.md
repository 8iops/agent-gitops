# Centurion mailbox projection

The optional RE8CH installation uses a customer-projected, immutable Secret
in the tenant-infrastructure namespace. The runtime does not read Kubernetes
Secrets through the API. The generic installation remains unchanged.
Enabling this requires the provider to deliver a new numbered projection first.
Never commit a provider credential or create a projection from a personal mailbox.

The source of truth is the two reviewed Stalwart service instances
centurion-zenith-mail and centurion-solaris-mail in re8ch-default. Confirm the
observed generation, tenant, identityUserRef and account agree with the provider.
The custody operator must supply exactly three files in eighti-centurion-mail-vN.

- credential-files.json maps the two providerCredentialRef values to
  /var/run/eighti-custody/zenith.json and /var/run/eighti-custody/solaris.json.
- zenith.json and solaris.json follow CredentialProjection in runtime/8i/bindings.go.
  Each uses its own app password, provider expiry and exactly mail.read and mail.send.

The installer pins the SHA-256 of the compact UTF-8 JSON array of metadata rows
ordered by file name. Each row contains the file name, provider credential reference,
tenant, identity user ID, provider account ID without the URI prefix, mailbox address
and HTTPS origin. Re-review this pin if the provider changes any of these fields.
The init process validates the private files before the server starts. A new
password or expiry alone does not change the pin.

After custody confirms the projection and the 8i runtime release provides
prepare-custody with --mail-binding-hash, render operations/releases/eighti_runtime.py
with the signed image, matching source revision and --mail-generation N.
Review the exact eighti-runtime diff and use the existing static release workflow.
The default render has no mail projection. Keep the generation when rerendering an
enabled release. Each rotation requires a fresh immutable generation and a rollout.
Retain the prior reviewed manifest for rollback. A disabled render removes the
mount and tools but does not revoke a provider credential.

Each agent must use its own authenticated session to check the connection list,
register its own reference only when needed, and verify the bound sender before
sending. Deployment readiness alone does not prove mail submission or delivery.
