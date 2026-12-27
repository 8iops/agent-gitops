# Merchant Catalog entry

One native Catalog workload owns a single HTTP entry per account. The
independent browser and provider share their own Unix socket and private
persistent storage. Catalog pausing an entry does not pause the browser.

The build context contains only `Dockerfile` and `main.go`. The reviewed
Catalog client binds `ARG WORKSPACE` to `a` or `b` in that Dockerfile before
submission. No build-time identity material is required. Use a new digest
when the source or account changes.

Before permitting a route, install a separate provider certificate for each
account. Dial the matching private Service on port 8787 with TLS and verify
its certificate for `merchant-mcp-<account>.re8ch.com` against public roots.
Only DNS-01 ownership proof is needed. No public DNS address or external
route is needed for the backend. Require a matching network policy allowing
only the corresponding Catalog pod to reach that account. The provider
validates PG Identity and invocation authorization. The entry trusts no user
headers for routing and cannot forward requests to the controller or CDP.

Use `go test -race main.go main_test.go` and `go vet main.go main_test.go`.
Acceptance also requires a real client probe via the authorized entry.
