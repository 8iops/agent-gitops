# Native 8i CLI distribution

The commit-addressed release publishes Linux AMD64, Linux ARM64 and macOS ARM64
executables. Each platform uses a real native GitHub-hosted runner, Rust 1.91.1,
locked dependencies, executable tests and its own build provenance. ARM pull
requests run tests and execute the built API listing commands without OIDC or
publication permission. The release build runs only on main workflow dispatch.

Publication waits for all three builds, validates the exact six-file asset set
and checksums, and refuses to overwrite an existing source-addressed release
with different bytes. A successful build for one platform never qualifies the
other platforms. Existing Linux AMD64 filenames remain compatible.

Choose an exact reviewed commit and download `eighti-PLATFORM` and its `.sha256`
from `https://github.com/8iops/agent-gitops/releases/tag/eighti-cli-COMMIT`.
Verify the checksum and publisher evidence before installing:

```sh
gh attestation verify ./eighti-PLATFORM --repo 8iops/agent-gitops \
  --signer-workflow 8iops/agent-gitops/.github/workflows/8i-cli-release.yml \
  --source-ref refs/heads/main --source-digest COMMIT --deny-self-hosted-runners
install -m755 ./eighti-PLATFORM ./eighti
./eighti api --service agent --list
```

Use `sha256sum -c` on Linux or `shasum -a 256 -c` on macOS for the supplied
checksum file. These are CLI packages, not customer cluster credentials or
installation/business acceptance receipts. Kubernetes installation still needs
an explicit customer identity, approved plan and qualified runtime package.
