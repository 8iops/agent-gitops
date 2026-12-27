FROM public.ecr.aws/docker/library/golang:1.25.0-alpine@sha256:f18a072054848d87a8077455f0ac8a25886f2397f88bfdd222d6fafbb5bba440 AS builder
WORKDIR /src
COPY main.go .
ARG WORKSPACE
RUN case "$WORKSPACE" in a|b) ;; *) exit 1;; esac && CGO_ENABLED=0 go build -trimpath -ldflags="-s -w -X main.workspace=$WORKSPACE" -o /merchant-entry main.go
FROM scratch
COPY --from=builder /etc/ssl/certs/ca-certificates.crt /etc/ssl/certs/ca-certificates.crt
COPY --from=builder /merchant-entry /merchant-entry
USER 65532:65532
ENV GOMEMLIMIT=160MiB GOMAXPROCS=1
EXPOSE 8787
ENTRYPOINT ["/merchant-entry"]
