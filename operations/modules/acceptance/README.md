# Independent customer acceptance harness

This is a local acceptance harness, not a product infrastructure controller or a RE8CH deployment path. It explicitly accepts only its dedicated loopback Kind context and native arm64 node. It does not use ambient Kubernetes context, tenant APIs, production credentials or Pillars services.

Standard customer prerequisites are bootstrap fixtures: PostgreSQL 18 with separate migration/runtime roles, external database/CA Secrets, namespace, installation record, lease and a NodePort exposure. The real product lifecycle uses the compiled native `eighti` executable and a reviewed immutable artifact lock. Existing credential Secrets are observed with metadata-only responses; values are not exported. Keep all generated custody and command receipts private (0600).

Typical commands are `bootstrap`, `prepare`, then `native --native-action plan --lifecycle install` and `native --native-action install --expect-plan <exact digest>`. Inspect actual deployment generation, Pod readiness, endpoints and `/readyz` separately. `Applied` alone is not business acceptance. Authenticate through the customer's real OIDC issuer and test the API/browser workflow before accepting persistence or usability.

`prepare --proof-dir` consumes a previously independently verified publisher receipt; it does not perform OCI signature verification itself. Verify the exact subject, issuer, source revision, workflow/ref and run first. Candidate locks are limited to this exact cluster/namespace UID and cannot promote global product qualification. Do not erase qualification gaps to install optional components.

The explicit `repair-initial-schema` operation exists to preserve and correct the recorded initial fixture prerequisite failure without dropping data. It is not a general SQL entry point. Canonical migrations remain unchanged. A fresh bootstrap applies 001/002/003; the runtime identity receives DML and cannot execute DDL. Customer database storage and external credentials are outside product-owned object inventory and remain after revoke. Stop and investigate unknown effects rather than rerunning them blindly.
