FROM golang:1.25.0-alpine@sha256:f18a072054848d87a8077455f0ac8a25886f2397f88bfdd222d6fafbb5bba440 AS build
WORKDIR /src
COPY runtime/stalwart-adapter/ /stalwart-adapter/
COPY runtime/8i/go.mod runtime/8i/go.sum ./
RUN go mod download
COPY runtime/8i/ ./
RUN CGO_ENABLED=0 go build -trimpath -ldflags='-s -w' -o /eighti ./cmd/8i
FROM scratch
COPY --from=build /etc/ssl/certs/ca-certificates.crt /etc/ssl/certs/ca-certificates.crt
COPY --from=build /eighti /eighti
USER 65532:65532
EXPOSE 8080
ENTRYPOINT ["/eighti"]
