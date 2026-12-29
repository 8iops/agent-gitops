//go:build !providerqa

package eighti

import (
	"context"
	"github.com/modelcontextprotocol/go-sdk/mcp"
	"net/http"
)

// Production processes discover providers through the catalog only.
type providerHarness struct{}

func (*Runtime) configureHarness(ms *mcp.Server) *mcp.Server { return ms }
func (*Runtime) mountHarness(*http.ServeMux, Authenticator)  {}

// Direct custody registration requires an embedded issuer. Catalog bindings
// are issued by the identity service, never accepted from a caller.
func (*Runtime) registerConnection(context.Context, Principal, string, []string) (Connection, error) {
	return Connection{}, fail(403, "credential_binding_denied")
}
