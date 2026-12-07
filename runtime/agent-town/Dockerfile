FROM --platform=$BUILDPLATFORM golang:1.25.0-alpine@sha256:f18a072054848d87a8077455f0ac8a25886f2397f88bfdd222d6fafbb5bba440 AS tool-probe-build
WORKDIR /src
COPY runtime/agent-town/tool-probe/go.mod runtime/agent-town/tool-probe/go.sum ./
RUN go mod download
COPY runtime/agent-town/tool-probe/ ./
RUN CGO_ENABLED=0 GOOS=linux GOARCH=amd64 go build -trimpath -ldflags='-s -w' -o /agent-tool-probe .
FROM scratch AS tool-probe-artifact
COPY --from=tool-probe-build /agent-tool-probe /agent-tool-probe

FROM ubuntu:24.04@sha256:168a88cc61bdd95c8f871e3903d4e0a525e340c2b28a70dadd6d1503ecc7c391
ARG TARGETARCH
RUN test "$TARGETARCH" = amd64 && apt-get update && DEBIAN_FRONTEND=noninteractive apt-get install -y --no-install-recommends ca-certificates curl git python3 python3-venv bubblewrap && rm -rf /var/lib/apt/lists/*
RUN python3 -m venv /opt/agent-checks && /opt/agent-checks/bin/pip install --no-cache-dir 'pytest>=8.3,<10' 'PyYAML>=6.0.2,<7' 'jsonschema>=4.23,<5'
WORKDIR /opt/codex
RUN curl -fsSL --retry 3 https://github.com/openai/codex/releases/download/rust-v0.174.0/codex-app-server-package-x86_64-unknown-linux-musl.tar.gz -o /tmp/codex.tar.gz && echo '506db37aa1abaeb3ef44abadb4f9971e2b54fd692acc5792f4fd77971d7c2eb2  /tmp/codex.tar.gz' | sha256sum -c - && tar -xzf /tmp/codex.tar.gz && rm /tmp/codex.tar.gz && bin/codex-app-server --version && git --version && python3 --version && command -v bwrap
ENV PATH="/opt/agent-checks/bin:/opt/codex/bin:/opt/codex/codex-path:/usr/bin:/bin" CODEX_HOME="/state/aurora" PYTHONDONTWRITEBYTECODE=1
COPY runtime/agent-town/bridge.py /app/bridge.py
COPY runtime/agent-town/event_pump.py /app/event_pump.py
COPY runtime/agent-town/mcp_proxy.py /app/mcp_proxy.py
COPY --from=tool-probe-build /agent-tool-probe /opt/agent-tools/agent-tool-probe
WORKDIR /state
ENTRYPOINT ["python3", "/app/bridge.py"]
