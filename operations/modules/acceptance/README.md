# Independent customer acceptance harness

This is a local acceptance harness, not a product infrastructure controller or a RE8CH deployment path. It explicitly accepts only its dedicated loopback Kind context and native arm64 node. It does not use ambient Kubernetes context, tenant APIs, production credentials or Pillars services.

Standard customer prerequisites are bootstrap fixtures: PostgreSQL 18 with separate migration/runtime roles, external database/CA Secrets, namespace, installation record, lease and a NodePort exposure. The real product lifecycle uses the compiled native `eighti` executable and a reviewed immutable artifact lock. Existing credential Secrets are observed with metadata-only responses; values are not exported. Keep all generated custody and command receipts private (0600).

Typical commands are `bootstrap`, `prepare`, then `native --native-action plan --lifecycle install` and `native --native-action install --expect-plan <exact digest>`. Inspect actual deployment generation, Pod readiness, endpoints and `/readyz` separately. `Applied` alone is not business acceptance. Authenticate through the customer's real OIDC issuer and test the API/browser workflow before accepting persistence or usability.

`prepare --proof-dir` consumes a previously independently verified publisher receipt; it does not perform OCI signature verification itself. Verify the exact subject, issuer, source revision, workflow/ref and run first. Candidate locks are limited to this exact cluster/namespace UID and cannot promote global product qualification. Do not erase qualification gaps to install optional components.

The explicit `repair-initial-schema` operation exists to preserve and correct the recorded initial fixture prerequisite failure without dropping data. It is not a general SQL entry point. Canonical migrations remain unchanged. A fresh bootstrap applies 001/002/003; the runtime identity receives DML and cannot execute DDL. Customer database storage and external credentials are outside product-owned object inventory and remain after revoke. Stop and investigate unknown effects rather than rerunning them blindly.

## Explicit local prerequisites and runnable entry points

This is not a one-command infrastructure installer. First create the dedicated native arm64 Kind cluster, publish its API on `127.0.0.1:19443`, map nodePort 30080 to host 18080, and save an explicit kubeconfig with context `kind-eighti-customer-acceptance`. Provide a real independent OIDC issuer, trusted JSON organization resolver, issuer audience and CA. Both endpoint hostnames must resolve and pass strict TLS from the Kind node/Pods. Provide the customer HTTPS front door on `https://resolver.127.0.0.1.sslip.io:18445` with that certificate SAN and reverse proxy it to host 18080. No certificate verification bypass is supported. The harness permits only this known public origin; it does not imply arbitrary DNS or certificate provisioning.

Use a Python environment containing `kubernetes`, `jsonschema`, and the repository's module requirements; build the native CLI with pinned toolchain and Cargo lock:

```sh
cargo +1.91.1 build --locked --manifest-path cli/8i/Cargo.toml
python operations/modules/acceptance/independent_customer.py bootstrap \
  --kubeconfig /absolute/customer/kubeconfig \
  --folder /absolute/private/acceptance \
  --ca-file /absolute/customer/ca.pem
# Wait for PostgreSQL startup and verify canonical schema migrations succeeded.
# Verify OCI provenance independently before using that proof directory.
python operations/modules/acceptance/independent_customer.py prepare \
  --kubeconfig /absolute/customer/kubeconfig \
  --folder /absolute/private/acceptance \
  --proof-dir /absolute/private/verified-image-proof \
  --public-origin https://resolver.127.0.0.1.sslip.io:18445
python operations/modules/acceptance/independent_customer.py native \
  --kubeconfig /absolute/customer/kubeconfig \
  --folder /absolute/private/acceptance \
  --cli /absolute/native/eighti --native-action plan --lifecycle install
# Review exact target, object identities and planDigest before approving:
python operations/modules/acceptance/independent_customer.py native \
  --kubeconfig /absolute/customer/kubeconfig \
  --folder /absolute/private/acceptance \
  --cli /absolute/native/eighti --native-action install \
  --expect-plan sha256:REPLACE_WITH_THE_ACTUAL_APPROVED_PLAN_DIGEST
```

The `bootstrap` response is not schema or runtime acceptance. Investigate any failed initializer before continuing; never delete a populated PVC to make it pass. PostgreSQL connection credentials are created only inside customer Secret custody. Real issuer users, PKCE/client-credentials flows, provider components and credential rotation are explicitly separate customer prerequisites and acceptance steps.
