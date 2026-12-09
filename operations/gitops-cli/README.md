# Native GitOps CLI

`gitops` is the repository-owned transport client for immutable Cloud SSA
artifacts. It replaces external delivery CLIs while preserving the established
OCI artifact contract.

```sh
gitops artifact push oci://registry.example/repository:tag \
  --path ./bundle --source https://github.com/example/repository \
  --revision main@sha1:<commit> --reproducible --output json

gitops artifact pull \
  oci://registry.example/repository@sha256:<digest> --output ./bundle
```

Push requires structured JSON evidence. Pull rejects tags and accepts only an
immutable SHA-256 manifest digest. Registry credentials come from the standard
Docker credential configuration populated by the workflow login step.

This command owns artifact transport only. Rendering, signing, signature
verification, authorization and Kubernetes writes remain separate bounded
steps in the Cloud SSA pipeline.

The client is built once per source revision for Linux amd64 and arm64 by
`gitops-cli-release.yml`. Each binary has GitHub build provenance and a
commit-addressed release asset. Production workflows install that asset with
`operations/gitops-cli-install.sh`, which rejects mutable versions and verifies
the pinned SHA-256 before execution. Go is needed by the release builder and
tests, not by delivery jobs.

Production jobs still check out their exact source revision because the Python
release engine, signed contracts, schemas, and rendered desired state are
reviewed inputs to the delivery transaction. A CLI-only consumer can run the
POSIX installer directly without a repository checkout.
