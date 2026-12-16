package eighti

import (
	"context"
	"crypto/sha256"
	"database/sql"
	"encoding/hex"
	"encoding/json"
	"errors"
	schema "github.com/santhosh-tekuri/jsonschema/v6"
	"net/http"
	"net/url"
	"regexp"
	"strconv"
	"strings"
	"sync"
)

type CatalogDefinition struct {
	Class    string `json:"class"`
	Endpoint string `json:"endpoint"`
	Protocol string `json:"protocol"`
	Binding  string `json:"bindingRef"`
	AuthMode string `json:"authMode"`
}
type CatalogTool struct {
	Name         string         `json:"name"`
	UpstreamName string         `json:"upstreamName"`
	InputSchema  map[string]any `json:"inputSchema"`
}
type catalogPublish struct {
	Server     string            `json:"serverRef"`
	Definition CatalogDefinition `json:"definition"`
	Tools      []CatalogTool     `json:"tools"`
}
type catalogChange struct {
	Server    string   `json:"serverRef"`
	Revision  string   `json:"revisionRef"`
	Expected  int64    `json:"expectedSequence"`
	Audiences []string `json:"audiences,omitempty"`
}

var catalogToolName = regexp.MustCompile(`^[A-Za-z0-9_.-]{1,128}$`)

func catalogName(s string) bool { return slug.MatchString(s) }
func validPublication(in catalogPublish) bool {
	d := in.Definition
	if !catalogName(in.Server) || len(d.Binding) < 1 || len(d.Binding) > 256 || strings.ContainsAny(d.Binding, "\x00\r\n") || len(in.Tools) < 1 || len(in.Tools) > 64 {
		return false
	}
	local := d.Class == "integration.mcp.meta"
	if local {
		if d.Endpoint != "/v1/meta/operations" || d.Protocol != "local-openapi" || d.AuthMode != "caller" {
			return false
		}
	} else {
		u, e := url.Parse(d.Endpoint)
		if e != nil || u.Scheme != "https" || u.Host == "" || u.User != nil || u.RawQuery != "" || u.Fragment != "" || !strings.HasPrefix(d.Class, "integration.mcp.") || len(d.Class) > 128 || d.Protocol != "streamable-http" || d.AuthMode != "binding-reference" {
			return false
		}
	}
	seen := map[string]bool{}
	for _, t := range in.Tools {
		if local {
			if t.UpstreamName != t.Name {
				return false
			}
			switch t.Name {
			case "definition.update", "agent.register", "access.grant", "access.revoke":
			default:
				return false
			}
		}
		if !catalogToolName.MatchString(t.Name) || !catalogToolName.MatchString(t.UpstreamName) || seen[t.Name] || t.InputSchema == nil || t.InputSchema["type"] != "object" {
			return false
		}
		seen[t.Name] = true
		// External references are not an implicit network or filesystem capability.
		if !localSchema(t.InputSchema) {
			return false
		}
		c := newCatalogCompiler()
		if c.AddResource("urn:eighti:tool", t.InputSchema) != nil {
			return false
		}
		if _, e := c.Compile("urn:eighti:tool"); e != nil {
			return false
		}
	}
	return true
}
func localSchema(v any) bool {
	node, ok := v.(map[string]any)
	if !ok {
		return true
	}
	for _, key := range []string{"$id", "$schema", "$dynamicRef"} {
		if _, present := node[key]; present {
			return false
		}
	}
	if ref, ok := node["$ref"]; ok {
		value, valid := ref.(string)
		if !valid || !strings.HasPrefix(value, "#") {
			return false
		}
	}
	if properties, ok := node["properties"].(map[string]any); ok {
		for _, child := range properties {
			if !localSchema(child) {
				return false
			}
		}
	}
	if child, present := node["items"]; present && !localSchema(child) {
		return false
	}
	return true
}

func catalogMutation(p Principal) error {
	if p.Role != "operator" && p.Role != "admin" {
		return fail(403, "operator_required")
	}
	return nil
}
func (r *Runtime) catalogLifecycleRoutes(mux *http.ServeMux, auth Authenticator) {
	mux.Handle("POST /v1/catalog/revisions", r.endpoint(auth, func(ctx context.Context, req *http.Request, p Principal) (any, error) {
		if e := catalogMutation(p); e != nil {
			return nil, e
		}
		var in catalogPublish
		if e := decodeCatalog(req, &in); e != nil {
			return nil, e
		}
		names := map[string]bool{}
		for _, tool := range in.Tools {
			if names[tool.Name] {
				return nil, fail(409, "duplicate_tool_name")
			}
			names[tool.Name] = true
		}
		if !validPublication(in) {
			return nil, fail(400, "invalid_publication")
		}
		encoded, e := json.Marshal([]any{p.Organization, in})
		if e != nil || !jsonSafeCatalog(in) {
			return nil, fail(400, "invalid_publication")
		}
		hash := sha256.Sum256(encoded)
		revision := "rev_" + hex.EncodeToString(hash[:])
		definition, _ := json.Marshal(in.Definition)
		tools, _ := json.Marshal(in.Tools)
		tx, e := r.s.db.BeginTx(ctx, nil)
		if e != nil {
			return nil, e
		}
		defer tx.Rollback()
		_, e = tx.ExecContext(ctx, `INSERT INTO eighti.catalog_revisions(owner_org,server_ref,revision_ref,definition,tools,created_by) VALUES($1,$2,$3,$4::jsonb,$5::jsonb,$6) ON CONFLICT DO NOTHING`, p.Organization, in.Server, revision, string(definition), string(tools), p.Subject)
		if e != nil {
			return nil, e
		}
		_, e = tx.ExecContext(ctx, `INSERT INTO eighti.catalog_heads(owner_org,server_ref) VALUES($1,$2) ON CONFLICT DO NOTHING`, p.Organization, in.Server)
		if e != nil {
			return nil, e
		}
		var sequence int64
		var revoked bool
		e = tx.QueryRowContext(ctx, `SELECT h.sequence,v.revoked FROM eighti.catalog_heads h JOIN eighti.catalog_revisions v USING(owner_org,server_ref) WHERE h.owner_org=$1 AND h.server_ref=$2 AND v.revision_ref=$3`, p.Organization, in.Server, revision).Scan(&sequence, &revoked)
		if e != nil {
			return nil, e
		}
		if e = tx.Commit(); e != nil {
			return nil, e
		}
		return map[string]any{"serverRef": in.Server, "revisionRef": revision, "sequence": sequence, "revoked": revoked}, nil
	}))
	for _, action := range []string{"audiences", "activate", "revoke"} {
		action := action
		mux.Handle("POST /v1/catalog/"+action, r.endpoint(auth, func(ctx context.Context, req *http.Request, p Principal) (any, error) {
			if e := catalogMutation(p); e != nil {
				return nil, e
			}
			var in catalogChange
			if e := decodeCatalog(req, &in); e != nil {
				return nil, e
			}
			if !catalogName(in.Server) || len(in.Revision) != 68 || !strings.HasPrefix(in.Revision, "rev_") || in.Expected < 0 {
				return nil, fail(400, "invalid_catalog_change")
			}
			if _, e := hex.DecodeString(in.Revision[4:]); e != nil {
				return nil, fail(400, "invalid_catalog_change")
			}
			if action != "audiences" && in.Audiences != nil {
				return nil, fail(400, "unexpected_audiences")
			}
			if action == "audiences" && in.Audiences == nil {
				return nil, fail(400, "audiences_required")
			}
			if len(in.Audiences) > 128 {
				return nil, fail(400, "invalid_audiences")
			}
			seen := map[string]bool{}
			for _, org := range in.Audiences {
				if !tenantName.MatchString(org) || seen[org] {
					return nil, fail(400, "invalid_audiences")
				}
				seen[org] = true
			}
			tx, e := r.s.db.BeginTx(ctx, nil)
			if e != nil {
				return nil, e
			}
			defer tx.Rollback()
			var seq int64
			var active bool
			var current sql.NullString
			e = tx.QueryRowContext(ctx, `SELECT sequence,active,revision_ref FROM eighti.catalog_heads WHERE owner_org=$1 AND server_ref=$2 FOR UPDATE`, p.Organization, in.Server).Scan(&seq, &active, &current)
			if e == sql.ErrNoRows {
				return nil, fail(404, "publication_unavailable")
			}
			if e != nil {
				return nil, e
			}
			if seq >= 9007199254740991 {
				return nil, fail(409, "catalog_sequence_exhausted")
			}
			if seq != in.Expected {
				return nil, fail(409, "catalog_sequence_changed")
			}
			var revoked bool
			e = tx.QueryRowContext(ctx, `SELECT revoked FROM eighti.catalog_revisions WHERE owner_org=$1 AND server_ref=$2 AND revision_ref=$3`, p.Organization, in.Server, in.Revision).Scan(&revoked)
			if e == sql.ErrNoRows {
				return nil, fail(404, "publication_unavailable")
			}
			if e != nil {
				return nil, e
			}
			if revoked {
				return nil, fail(409, "revision_revoked")
			}
			switch action {
			case "audiences":
				_, e = tx.ExecContext(ctx, `DELETE FROM eighti.catalog_audiences WHERE owner_org=$1 AND server_ref=$2 AND revision_ref=$3`, p.Organization, in.Server, in.Revision)
				if e != nil {
					return nil, e
				}
				for org := range seen {
					if _, e = tx.ExecContext(ctx, `INSERT INTO eighti.catalog_audiences(owner_org,server_ref,revision_ref,audience_org) VALUES($1,$2,$3,$4)`, p.Organization, in.Server, in.Revision, org); e != nil {
						return nil, e
					}
				}
			case "activate":
				current = sql.NullString{String: in.Revision, Valid: true}
				active = true
			case "revoke":
				if current.String == in.Revision {
					active = false
				}
				_, e = tx.ExecContext(ctx, `UPDATE eighti.catalog_revisions SET revoked=true WHERE owner_org=$1 AND server_ref=$2 AND revision_ref=$3`, p.Organization, in.Server, in.Revision)
				if e != nil {
					return nil, e
				}
			}
			_, e = tx.ExecContext(ctx, `UPDATE eighti.catalog_heads SET sequence=sequence+1,active=$1,revision_ref=$2 WHERE owner_org=$3 AND server_ref=$4`, active, current, p.Organization, in.Server)
			if e != nil {
				return nil, e
			}
			if e = tx.Commit(); e != nil {
				return nil, e
			}
			return map[string]any{"serverRef": in.Server, "revisionRef": in.Revision, "sequence": seq + 1, "active": active && current.String == in.Revision}, nil
		}))
	}
	mux.Handle("GET /v1/catalog/publications", r.endpoint(auth, func(ctx context.Context, _ *http.Request, p Principal) (any, error) {
		rows, e := r.s.db.QueryContext(ctx, `SELECT v.server_ref,v.revision_ref,h.sequence,(h.active AND h.revision_ref=v.revision_ref),v.revoked,v.definition,v.tools,coalesce((SELECT jsonb_agg(a.audience_org ORDER BY a.audience_org) FROM eighti.catalog_audiences a WHERE a.owner_org=v.owner_org AND a.server_ref=v.server_ref AND a.revision_ref=v.revision_ref),'[]'::jsonb) FROM eighti.catalog_revisions v JOIN eighti.catalog_heads h USING(owner_org,server_ref) WHERE v.owner_org=$1 ORDER BY v.server_ref,v.revision_ref`, p.Organization)
		if e != nil {
			return nil, e
		}
		defer rows.Close()
		out := []map[string]any{}
		for rows.Next() {
			var server, revision string
			var seq int64
			var active, revoked bool
			var d, t, a json.RawMessage
			if e = rows.Scan(&server, &revision, &seq, &active, &revoked, &d, &t, &a); e != nil {
				return nil, e
			}
			out = append(out, map[string]any{"serverRef": server, "revisionRef": revision, "sequence": seq, "active": active, "revoked": revoked, "definition": d, "tools": t, "audiences": a})
		}
		return map[string]any{"items": out}, rows.Err()
	}))
}

func jsonSafeCatalog(value any) bool {
	raw, e := json.Marshal(value)
	if e != nil {
		return false
	}
	var v any
	if json.Unmarshal(raw, &v) != nil {
		return false
	}
	var check func(any) bool
	check = func(v any) bool {
		switch x := v.(type) {
		case string:
			return !strings.ContainsRune(x, 0)
		case []any:
			for _, v := range x {
				if !check(v) {
					return false
				}
			}
		case map[string]any:
			for k, v := range x {
				if strings.ContainsRune(k, 0) || !check(v) {
					return false
				}
			}
		}
		return true
	}
	return check(v)
}

var catalogSchemas sync.Map

func decodeCatalog(req *http.Request, out any) error {
	var value map[string]any
	if e := decode(req, &value); e != nil {
		return e
	}
	loaded, ok := catalogSchemas.Load(req.URL.Path)
	if !ok {
		var doc any
		if json.Unmarshal(OpenAPI, &doc) != nil {
			return fail(503, "catalog_contract_unavailable")
		}
		normalizeContractRegex(doc)
		c := newCatalogCompiler()
		c.AssertFormat()
		if c.AddResource("urn:eighti:catalog-contract", doc) != nil {
			return fail(503, "catalog_contract_unavailable")
		}
		compiled, e := c.Compile("urn:eighti:catalog-contract#/paths/" + strings.ReplaceAll(req.URL.Path, "/", "~1") + "/post/requestBody/content/application~1json/schema")
		if e != nil {
			return fail(503, "catalog_contract_unavailable")
		}
		catalogSchemas.Store(req.URL.Path, compiled)
		loaded = compiled
	}
	if loaded.(*schema.Schema).Validate(value) != nil || !jsonSafeCatalog(value) {
		return fail(400, "invalid_catalog_request")
	}
	raw, e := json.Marshal(value)
	if e != nil || json.Unmarshal(raw, out) != nil {
		return fail(400, "invalid_catalog_request")
	}
	return nil
}

// Canonical patterns use explicit Unicode escapes. Go RE2 expects those code
// points literally; normalize only our trusted contract, never caller schemas.
var contractUnicodeEscape = regexp.MustCompile(`\\u([0-9a-fA-F]{4})`)

func normalizeContractRegex(v any) {
	switch x := v.(type) {
	case map[string]any:
		for k, v := range x {
			if k == "pattern" {
				if p, ok := v.(string); ok {
					x[k] = contractUnicodeEscape.ReplaceAllStringFunc(p, func(s string) string { n, _ := strconv.ParseUint(s[2:], 16, 16); return string(rune(n)) })
				}
			} else {
				normalizeContractRegex(v)
			}
		}
	case []any:
		for _, v := range x {
			normalizeContractRegex(v)
		}
	}
}

type catalogSchemaLoader struct{}

func (catalogSchemaLoader) Load(string) (any, error) {
	return nil, errors.New("external catalog schema resources are not a capability")
}
func newCatalogCompiler() *schema.Compiler {
	c := schema.NewCompiler()
	c.UseLoader(catalogSchemaLoader{})
	return c
}
