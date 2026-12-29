package eighti

import (
	"context"
	"crypto/sha256"
	"encoding/json"
	"errors"
	"fmt"
	"io"
	"net/http"
	"os"
	"strings"
	"time"

	"github.com/go-jose/go-jose/v4"
	"github.com/go-jose/go-jose/v4/jwt"
)

// This file is projected by the installation operator. It contains public
// metadata only. No endpoint, token, or scope is chosen by the caller.
type installedPublication struct {
	Owner       string              `json:"ownerOrganization"`
	Audiences   []string            `json:"audiences"`
	Sequence    int64               `json:"sequence"`
	Publication catalogPublish      `json:"publication"`
	Required    map[string][]string `json:"requiredScopes"`
	revision    string
}

var invalidInstallation = errors.New("invalid installed catalog")

func (r *Runtime) ConfigureInstalledCatalog(path string, authority string) error {
	var a directoryAuthority
	if path == "" || json.Unmarshal([]byte(authority), &a) != nil || a.validatePins() != nil {
		return invalidInstallation
	}
	r.installedCatalogPath, r.catalogAuthority = path, &a
	return nil
}

func (r *Runtime) installedCatalog(tenant string) ([]installedPublication, error) {
	if r.installedCatalogPath == "" || r.catalogAuthority == nil {
		return nil, nil
	}
	f, err := os.Open(r.installedCatalogPath)
	if os.IsNotExist(err) {
		return nil, nil
	}
	if err != nil {
		return nil, invalidInstallation
	}
	defer f.Close()
	st, err := f.Stat()
	if err != nil || !st.Mode().IsRegular() || st.Size() > 1048576 {
		return nil, invalidInstallation
	}
	dec := json.NewDecoder(io.LimitReader(f, 1048577))
	dec.DisallowUnknownFields()
	var entries []installedPublication
	if dec.Decode(&entries) != nil || dec.Decode(new(any)) != io.EOF || entries == nil {
		return nil, invalidInstallation
	}
	var visible []installedPublication
	seen := map[string]bool{}
	for _, e := range entries {
		p := e.Publication
		if e.Owner != r.catalogAuthority.Owner || e.Sequence < 1 || seen[p.Server] || len(e.Audiences) == 0 || !validPublication(p) || !jsonSafeCatalog(e) || p.Definition.Protocol != "streamable-http" || !strings.HasPrefix(p.Definition.Binding, "tool://"+e.Owner+"/") || len(e.Required) != len(p.Tools) {
			return nil, invalidInstallation
		}
		seen[p.Server] = true
		for _, t := range p.Tools {
			scopes := e.Required[t.Name]
			if len(scopes) == 0 || len(scopes) > 16 || !exactScopes(scopes, scopes) {
				return nil, invalidInstallation
			}
		}
		raw, err := json.Marshal(e)
		if err != nil {
			return nil, invalidInstallation
		}
		e.revision = fmt.Sprintf("rev_%x", sha256.Sum256(raw))
		allowed := map[string]bool{}
		for _, org := range e.Audiences {
			pin, ok := r.catalogAuthority.readPins(org)
			if !ok || pin.CatalogBinding == "" || allowed[org] {
				return nil, invalidInstallation
			}
			allowed[org] = true
		}
		if allowed[tenant] {
			visible = append(visible, e)
		}
	}
	return visible, nil
}

func exactScopes(required, granted []string) bool {
	if len(required) == 0 || len(required) != len(granted) {
		return false
	}
	have := map[string]bool{}
	for _, s := range granted {
		if strings.TrimSpace(s) == "" || have[s] {
			return false
		}
		have[s] = true
	}
	for _, s := range required {
		if !have[s] {
			return false
		}
		delete(have, s)
	}
	return true
}

func (r *Runtime) installedEntries(org string) []CatalogEntry {
	entries, err := r.installedCatalog(org)
	if err != nil {
		return nil
	} // Fail closed without hiding unrelated SQL publications.
	var out []CatalogEntry
	for _, e := range entries {
		for _, tool := range e.Publication.Tools {
			schema, _ := json.Marshal(tool.InputSchema)
			definition, _ := json.Marshal(struct {
				CatalogTool
				Required []string `json:"requiredScopes"`
				Binding  string   `json:"toolRef"`
			}{tool, e.Required[tool.Name], e.Publication.Definition.Binding})
			out = append(out, CatalogEntry{ServerRef: e.Publication.Server, OwnerOrganization: e.Owner, Revision: e.revision, Sequence: e.Sequence, ToolName: tool.Name, InputSchema: schema, Definition: definition})
		}
	}
	return out
}

func (a directoryAuthority) authorizeInstalled(raw string, p Principal, e installedPublication, in invocationRequest) bool {
	if len(raw) == 0 || len(raw) > 16384 || !directoryID.MatchString(p.Subject) || p.Subject == "00000000-0000-0000-0000-000000000000" {
		return false
	}
	t, err := jwt.ParseSigned(raw, []jose.SignatureAlgorithm{jose.RS256})
	if err != nil || len(t.Headers) != 1 || t.Headers[0].KeyID == "" {
		return false
	}
	keys := a.JWKS.Key(t.Headers[0].KeyID)
	var c directoryClaims
	now := time.Now()
	if len(keys) != 1 || t.Claims(keys[0].Key, &c) != nil || c.ValidateWithLeeway(jwt.Expected{Issuer: a.Issuer, Subject: p.Subject, Time: now}, 0) != nil || c.IssuedAt == nil || c.Expiry == nil || !c.Expiry.Time().After(now) || c.Expiry.Time().Sub(c.IssuedAt.Time()) > 5*time.Minute || !directoryID.MatchString(c.ID) {
		return false
	}
	binding, _ := in.Arguments["connectionRef"].(string)
	return binding != "" && c.Binding == binding && c.Subject == p.Subject && c.Tenant == p.Organization && c.Tool == e.Publication.Definition.Binding && c.Owner == e.Owner && len(c.Audience) == 1 && c.Audience[0] == e.Publication.Definition.Endpoint && exactScopes(e.Required[in.Tool], c.Scopes)
}

func (r *Runtime) invokeInstalled(ctx context.Context, req *http.Request, p Principal, in invocationRequest) (any, error) {
	proofs := req.Header.Values("X-8i-Invocation")
	if len(proofs) != 1 || proofs[0] == "" {
		return nil, fail(403, "upstream_binding_denied")
	}
	entries, err := r.installedCatalog(p.Organization)
	if err != nil {
		return nil, fail(503, "publication_invalid")
	}
	for _, e := range entries {
		if in.Server != e.Publication.Server || in.Revision != e.revision {
			continue
		}
		for _, tool := range e.Publication.Tools {
			if tool.Name != in.Tool {
				continue
			}
			if !r.catalogAuthority.authorizeInstalled(proofs[0], p, e, in) {
				return nil, fail(403, "upstream_binding_denied")
			}
			if err := validateCatalogArguments(tool, in); err != nil {
				return nil, err
			}
			return callUpstream(ctx, in, tool, UpstreamBinding{Endpoint: e.Publication.Definition.Endpoint}, proofs[0])
		}
	}
	return nil, fail(404, "publication_unavailable")
}
