FROM --platform=$BUILDPLATFORM public.ecr.aws/docker/library/golang:1.25.0-alpine@sha256:f18a072054848d87a8077455f0ac8a25886f2397f88bfdd222d6fafbb5bba440 AS build
WORKDIR /src
COPY go.mod main.go public.go ./
ARG TARGETOS
ARG TARGETARCH
RUN CGO_ENABLED=0 GOOS="$TARGETOS" GOARCH="$TARGETARCH" go build -trimpath -ldflags="-s -w" -o /merchant-relay .
FROM scratch
COPY --from=build /etc/ssl/certs/ca-certificates.crt /etc/ssl/certs/ca-certificates.crt
COPY --from=build /merchant-relay /merchant-relay
USER 65532:65532
ENV GOMEMLIMIT=96MiB GOMAXPROCS=2
EXPOSE 18081 18082 18083 18084
ENTRYPOINT ["/merchant-relay"]
