package eighti

import (
	"context"
	"encoding/json"
	"net/http"
)

// DirectoryGrant is a live, single-operation authorization. The caller cannot
// select a provider URL or an arbitrary tools/list entry.
type DirectoryGrant struct {
	Name, Tool, Scope, Binding, Audience, Revision string
}

type ShadowReads struct {
	runtime  *Runtime
	pins     directoryAuthority
	provider http.Handler
}

func (r *Runtime) ShadowReads(config string) (*ShadowReads, error) {
	// A missing delegation must never fall through to a native user read.
	h, err := r.WithDirectoryInvocation(http.NotFoundHandler(), config)
	var a directoryAuthority
	if err != nil || json.Unmarshal([]byte(config), &a) != nil || a.Tenant != a.Owner || a.CatalogBinding == "" || a.Owner != "8iops" {
		return nil, denyDirectory
	}
	return &ShadowReads{runtime: r, pins: a, provider: h}, nil
}

func (s *ShadowReads) Grants(ctx context.Context, p Principal) ([]DirectoryGrant, error) {
	pins, ok := s.pins.readPins(p.Organization)
	if !ok || !validPrincipal(p) {
		return nil, denyDirectory
	}
	rows, err := s.runtime.s.db.QueryContext(ctx, `SELECT tool_ref,scope,binding_ref,audience,revision_ref
 FROM eighti.active_read_grants WHERE tenant=$1 AND owner_org=$2 AND audience=$3`, p.Organization, s.pins.Owner, s.pins.Audience)
	if err != nil {
		return nil, err
	}
	defer rows.Close()
	var grants []DirectoryGrant
	seen := map[string]bool{}
	for rows.Next() {
		var g DirectoryGrant
		if err := rows.Scan(&g.Tool, &g.Scope, &g.Binding, &g.Audience, &g.Revision); err != nil {
			return nil, err
		}
		switch {
		case g.Tool == "tool://8iops/agent-directory" && g.Scope == "agents.read" && pins.Binding != "" && g.Binding == pins.Binding:
			g.Name = "oas_list_agents"
		case g.Tool == "tool://8iops/tool-catalog" && g.Scope == "catalog.read" && pins.CatalogBinding != "" && g.Binding == pins.CatalogBinding:
			g.Name = "oas_list_catalog"
		default:
			continue
		}
		if g.Revision == "" || seen[g.Name] {
			return nil, denyDirectory
		}
		seen[g.Name] = true
		grants = append(grants, g)
	}
	return grants, rows.Err()
}

// Read invokes the normal provider in-process. Its authenticated endpoint still
// verifies the delegation, consumes its unique ID and persists the usage receipt.
func (s *ShadowReads) Read(ctx context.Context, p Principal, g DirectoryGrant, raw string) (string, error) {
	if !validPrincipal(p) || (g.Name != "oas_list_agents" && g.Name != "oas_list_catalog") || raw == "" || len(raw) > 16000 {
		return "", denyDirectory
	}
	path := "/v1/agents"
	var verifier Authenticator = s.pins
	if g.Name == "oas_list_catalog" {
		path = "/v1/catalog"
		verifier = catalogReadAuthority{s.pins}
	}
	delegated, usage, err := authenticateRead(ctx, verifier, raw)
	if err != nil || usage == nil || delegated.Subject != p.Subject || delegated.Organization != p.Organization ||
		usage.claims.Binding != g.Binding || usage.claims.Tool != g.Tool || usage.claims.Scopes[0] != g.Scope ||
		usage.claims.Audience[0] != g.Audience || usage.check(ctx, s.runtime) != nil || usage.revision != g.Revision {
		return "", denyDirectory
	}
	req, err := http.NewRequestWithContext(ctx, http.MethodGet, path, nil)
	if err != nil {
		return "", denyDirectory
	}
	req.Header.Set("Authorization", "Bearer "+raw)
	w := &componentResponse{header: make(http.Header), Code: 200}
	s.provider.ServeHTTP(w, req)
	if w.Code != http.StatusOK || w.overflow || !json.Valid(w.Body.Bytes()) {
		return "", denyDirectory
	}
	return w.Body.String(), nil
}
