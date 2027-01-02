FROM mirror.gcr.io/library/golang:1.27.5-bookworm@sha256:d545147393d9f53226bb60624f0f53a6173493c9d3eb456ec800e15b9152036e AS go
RUN CGO_ENABLED=0 go install golang.org/x/tools/gopls@v0.25.0

FROM mirror.gcr.io/library/python:3.13-bookworm@sha256:13fd93ea124518ab0c504b2eabd13e11d22706a958c82c0091b0399f22c2f82f
COPY --from=go /usr/local/go /usr/local/go
COPY --from=go /go/bin/gopls /usr/local/bin/gopls
ENV GOTOOLCHAIN=local SERENA_USAGE_REPORTING=false PYRIGHT_PYTHON_IGNORE_WARNINGS=1 PIP_DISABLE_PIP_VERSION_CHECK=1 PIP_ROOT_USER_ACTION=ignore
# Serena keeps its own packages, so a project's requirements cannot break the lookup.
RUN python -m venv /opt/lookup && /opt/lookup/bin/pip install --no-cache-dir serena-agent==2.1.0 'pyright[nodejs]==1.1.403' && \
    /opt/lookup/bin/pyright --version && ln -s /opt/lookup/bin/pyright /opt/lookup/bin/pyright-langserver /usr/local/bin/ && \
    pip install --no-cache-dir uv==0.9.18 ruff==0.14.10 pytest==8.4.2 PyYAML==6.0.3 'cryptography>=46,<51' 'jsonschema>=4.23,<5' 'requests>=2.32,<3'
COPY --chmod=0755 code-lookup /usr/local/bin/code-lookup
RUN useradd --create-home --uid 1000 agent && install -d -o agent -g agent /workspace
ENV PATH=/usr/local/bin:/usr/local/go/bin:/usr/bin:/bin:/home/agent/go/bin:/home/agent/.local/bin GOPATH=/home/agent/go HOME=/home/agent
# No USER here: a provider can step down from root but not back up. task.toml names user 1000.
WORKDIR /workspace
CMD ["sleep", "infinity"]
