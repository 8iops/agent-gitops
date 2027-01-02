FROM mirror.gcr.io/library/golang:1.27.5-bookworm@sha256:d545147393d9f53226bb60624f0f53a6173493c9d3eb456ec800e15b9152036e AS go
RUN CGO_ENABLED=0 go install golang.org/x/tools/gopls@v0.25.0

FROM mirror.gcr.io/library/python:3.13-slim-bookworm@sha256:e7eb637a371cde6969075753238611dfda78dc9eeea4b5790708ebf4f1addee7
RUN apt-get update && apt-get install -y --no-install-recommends ca-certificates git && rm -rf /var/lib/apt/lists/*
COPY --from=go /usr/local/go /usr/local/go
COPY --from=go /go/bin/gopls /usr/local/bin/gopls
COPY requirements.txt /app/
ENV PATH=/usr/local/bin:/usr/local/go/bin:/usr/bin:/bin PYRIGHT_PYTHON_CACHE_DIR=/opt/pyright PYRIGHT_PYTHON_IGNORE_WARNINGS=1 PYTHONDONTWRITEBYTECODE=1 \
    HOME=/data GOPATH=/data/go GOCACHE=/data/go-build GOTOOLCHAIN=local GOFLAGS=-mod=readonly
# The pyright wrapper fetches its JavaScript on first use. Do that here, because the root is read-only later.
RUN pip install --no-cache-dir -r /app/requirements.txt && pyright --version && chmod -R a+rX /opt/pyright && rm -rf /data && mkdir /data && chown 65532:65532 /data
COPY server.py /app/
USER 65532:65532
EXPOSE 8080
ENTRYPOINT ["python", "/app/server.py"]
