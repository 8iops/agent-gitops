//go:build providerqa

package eighti

import (
	_ "embed"
	"github.com/modelcontextprotocol/go-sdk/mcp"
	"net/http"
)

//go:embed stalwart-openapi.json
var StalwartOpenAPI []byte

type providerHarness struct{ stalwart *StalwartConfig }

func (r *Runtime) configureHarness(ms *mcp.Server) *mcp.Server {
	if r.stalwart == nil {
		return ms
	}
	admin := r.MCP()
	r.addStalwartTools(ms, false)
	r.addStalwartTools(admin, true)
	return admin
}
func (r *Runtime) mountHarness(mux *http.ServeMux, auth Authenticator) {
	r.stalwartRoutes(mux, auth)
}
