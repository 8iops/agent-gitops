FROM --platform=$BUILDPLATFORM public.ecr.aws/docker/library/golang:1.25.0-alpine@sha256:f18a072054848d87a8077455f0ac8a25886f2397f88bfdd222d6fafbb5bba440 AS build
WORKDIR /src
COPY runtime/stalwart-adapter/ /stalwart-adapter/
COPY runtime/8i/go.mod runtime/8i/go.sum ./
RUN go mod download
COPY runtime/8i/ ./
ARG TARGETOS
ARG TARGETARCH
RUN case "$TARGETOS/$TARGETARCH" in linux/amd64|linux/arm64) ;; *) exit 1 ;; esac \
 && CGO_ENABLED=0 GOOS="$TARGETOS" GOARCH="$TARGETARCH" go build -trimpath -ldflags='-s -w' -o /eighti ./cmd/8i \
 && CGO_ENABLED=0 GOOS="$TARGETOS" GOARCH="$TARGETARCH" go build -trimpath -ldflags='-s -w' -o /github-issue ./cmd/github-issue \
 && CGO_ENABLED=0 GOOS="$TARGETOS" GOARCH="$TARGETARCH" go build -trimpath -ldflags='-s -w' -o /model-discovery ./cmd/model-discovery \
 && CGO_ENABLED=0 GOOS="$TARGETOS" GOARCH="$TARGETARCH" go build -trimpath -ldflags='-s -w' -o /managed-event ./cmd/managed-event
FROM scratch
COPY --from=build /etc/ssl/certs/ca-certificates.crt /etc/ssl/certs/ca-certificates.crt
COPY --from=build /eighti /eighti
COPY --from=build /github-issue /github-issue
COPY --from=build /model-discovery /model-discovery
COPY --from=build /managed-event /managed-event
USER 65532:65532
EXPOSE 8080
ENTRYPOINT ["/eighti"]
