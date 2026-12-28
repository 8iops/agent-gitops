FROM --platform=$BUILDPLATFORM public.ecr.aws/docker/library/golang:1.25.0-alpine@sha256:f18a072054848d87a8077455f0ac8a25886f2397f88bfdd222d6fafbb5bba440 AS tool-probe-build
WORKDIR /src
COPY runtime/agent-town/tool-probe/go.mod runtime/agent-town/tool-probe/go.sum ./
RUN go mod download
COPY runtime/agent-town/tool-probe/ ./
RUN CGO_ENABLED=0 GOOS=linux GOARCH=amd64 go build -trimpath -ldflags='-s -w' -o /agent-tool-probe .
FROM scratch AS tool-probe-artifact
COPY --from=tool-probe-build /agent-tool-probe /agent-tool-probe

# Jammy-signed software packages for the existing Jammy Cube guest. No guest
# DNS or ordinary internet is opened to install the isolated runtime dependency.
FROM public.ecr.aws/docker/library/ubuntu:22.04@sha256:b000e69a50ff940390233025e7a337fb8469b509e2334fa4d018ac30f3e18cdb AS cube-python-packages
RUN apt-get -o APT::Get::AllowUnauthenticated=false -o Acquire::AllowInsecureRepositories=false -o Acquire::AllowDowngradeToInsecureRepositories=false update && apt-get -y --download-only --no-install-recommends -o APT::Keep-Downloaded-Packages=true -o APT::Get::AllowUnauthenticated=false -o Acquire::AllowInsecureRepositories=false install python3 ca-certificates git && mkdir -p /opt/guest-python-packages/proof && cp /var/cache/apt/archives/*.deb /opt/guest-python-packages/ && cp /var/lib/apt/lists/*InRelease /opt/guest-python-packages/proof/ && cp /usr/share/keyrings/ubuntu-archive-keyring.gpg /opt/guest-python-packages/proof/ && for release in /opt/guest-python-packages/proof/*InRelease; do gpgv --keyring /opt/guest-python-packages/proof/ubuntu-archive-keyring.gpg "$release"; done && cd /opt/guest-python-packages && sha256sum *.deb > SHA256SUMS && test -n "$(find . -maxdepth 1 -name 'python3_*.deb' -print)" && test -n "$(find . -maxdepth 1 -name 'libpython3.10-stdlib_*.deb' -print)"

FROM public.ecr.aws/docker/library/ubuntu:24.04@sha256:168a88cc61bdd95c8f871e3903d4e0a525e340c2b28a70dadd6d1503ecc7c391
ARG TARGETARCH
RUN test "$TARGETARCH" = amd64 && apt-get update && DEBIAN_FRONTEND=noninteractive apt-get install -y --no-install-recommends ca-certificates curl git gh openssl python3 python3-venv bubblewrap && rm -rf /var/lib/apt/lists/*
RUN python3 -m venv /opt/agent-checks && /opt/agent-checks/bin/pip install --no-cache-dir 'pytest>=8.3,<10' 'PyYAML>=6.0.2,<7' 'cryptography>=46,<51' 'jsonschema>=4.23,<5'
WORKDIR /opt/codex
RUN curl -fsSL --retry 3 https://github.com/openai/codex/releases/download/rust-v0.174.0/codex-app-server-package-x86_64-unknown-linux-musl.tar.gz -o /tmp/codex.tar.gz && echo '506db37aa1abaeb3ef44abadb4f9971e2b54fd692acc5792f4fd77971d7c2eb2  /tmp/codex.tar.gz' | sha256sum -c - && tar -xzf /tmp/codex.tar.gz && rm /tmp/codex.tar.gz && bin/codex-app-server --version && git --version && python3 --version && command -v bwrap
ENV PATH="/opt/agent-checks/bin:/opt/codex/bin:/opt/codex/codex-path:/usr/bin:/bin" CODEX_HOME="/state/aurora" PYTHONDONTWRITEBYTECODE=1
RUN set -eu; \
    ln -s codex-app-server /opt/codex/bin/apply_patch; \
    test "$(command -v apply_patch)" = /opt/codex/bin/apply_patch; \
    scratch="$(mktemp -d)"; \
    trap 'rm -rf "$scratch"' EXIT; \
    cd "$scratch"; \
    printf '%s\n' '*** Begin Patch' '*** Add File: probe.txt' '+patched' '*** End Patch' | apply_patch; \
    test "$(cat probe.txt)" = patched
COPY product/github_apps/owner_identity.py product/github_apps/owner_links.py /app/product/github_apps/
COPY product/github_apps/centurion.py product/github_apps/hosted.py product/github_apps/installer.py product/github_apps/inspect_consumer.py product/github_apps/catalog.json /app/product/github_apps/
COPY product/github_apps/named_draft.py /app/product/github_apps/
COPY runtime/agent-town/8i-github /usr/bin/8i-github
COPY runtime/agent-town/coord_*.py /app/
COPY runtime/agent-town/coordinator_memory.py runtime/agent-town/coordinator_routes.json /app/
COPY runtime/agent-town/scan_runtime.py /app/scan_runtime.py
RUN test -x /usr/bin/gh && test -x /usr/bin/8i-github && /usr/bin/python3 -I /app/scan_runtime.py --help >/dev/null
COPY runtime/agent-town/history.py /app/history.py
COPY runtime/agent-town/bridge.py /app/bridge.py
COPY runtime/agent-town/owner_peer.py runtime/agent-town/owner_multi.py /app/
COPY runtime/agent-town/owner_lease.py runtime/agent-town/owner_wake.py /app/
COPY runtime/agent-town/repair_web.py /app/
COPY runtime/agent-town/peer_reply.py /app/
COPY runtime/agent-town/owner_edits.py runtime/agent-town/owner_worker.py /app/
COPY runtime/agent-town/native/native.py runtime/agent-town/native/verify.py /app/
COPY runtime/agent-town/event_pump.py /app/event_pump.py
COPY runtime/agent-town/guest_launcher.py /app/guest_launcher.py
COPY runtime/agent-town/mcp_proxy.py runtime/agent-town/controlled_endpoint.py runtime/agent-town/model_relay.py runtime/agent-town/private_relay.py runtime/agent-town/isolated_runtime.py runtime/agent-town/event_transport.py runtime/agent-town/official-cli.json /app/
COPY --from=tool-probe-build /agent-tool-probe /opt/agent-tools/agent-tool-probe
COPY --from=cube-python-packages /opt/guest-python-packages/ /opt/guest-python-packages/
WORKDIR /state
ENTRYPOINT ["python3", "/app/bridge.py"]
