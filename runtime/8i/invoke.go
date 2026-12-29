package eighti

import (
	"bytes"
	"context"
	"crypto/tls"
	"crypto/x509"
	"encoding/json"
	"errors"
	"github.com/modelcontextprotocol/go-sdk/mcp"

	"io"
	"net/http"
	"net/url"
	"os"
	"strings"
	"syscall"
	"time"
)

// UpstreamBinding is customer-owned custody configuration. References and HTTPS
// endpoints are non-secret; token file bytes are read fresh for every invocation.
type UpstreamBinding struct {
	Endpoint          string                       `json:"endpoint"`
	OwnerOrganization string                       `json:"ownerOrganization"`
	AllowedTools      []string                     `json:"allowedTools"`
	MinimumRole       string                       `json:"minimumRole,omitempty"`
	TokenFile         string                       `json:"tokenFile,omitempty"`
	PrincipalTokens   map[string]map[string]string `json:"principalTokens,omitempty"`
	CAFile            string                       `json:"caFile,omitempty"`
}

func (r *Runtime) ConfigureUpstreams(bindings map[string]UpstreamBinding) error {
	if err := validateUpstreams(bindings); err != nil {
		return err
	}
	r.upstreams, r.upstreamFile = bindings, ""
	return nil
}

// ConfigureUpstreamFile validates the initial projection. The path, not its
// contents, is retained. Operators replace it atomically (e.g. Secret volumes).
func (r *Runtime) ConfigureUpstreamFile(path string) error {
	// An optional identity projection may arrive after the Pod starts. No
	// upstream can be invoked while that file is missing.
	if path == "" {
		return errors.New("empty upstream configuration path")
	}
	if _, err := loadUpstreams(path); err != nil && !os.IsNotExist(err) {
		return err
	}
	r.upstreams, r.upstreamFile = nil, path
	return nil
}

func loadUpstreams(path string) (map[string]UpstreamBinding, error) {
	raw, e := os.ReadFile(path)
	if e != nil {
		return nil, e
	}
	var bindings map[string]UpstreamBinding
	d := json.NewDecoder(bytes.NewReader(raw))
	d.DisallowUnknownFields()
	if d.Decode(&bindings) != nil || d.Decode(new(any)) != io.EOF || bindings == nil {
		return nil, errors.New("invalid upstream configuration")
	}
	return bindings, validateUpstreams(bindings)
}

func validateUpstreams(bindings map[string]UpstreamBinding) error {
	for ref, b := range bindings {
		if (b.TokenFile != "") == (b.PrincipalTokens != nil) {
			return errors.New("expected one upstream credential source")
		}
		for tenant, subjects := range b.PrincipalTokens {
			if !tenantName.MatchString(tenant) {
				return errors.New("invalid upstream tenant")
			}
			for sub, path := range subjects {
				if strings.TrimSpace(sub) == "" || path == "" {
					return errors.New("invalid upstream principal")
				}
			}
		}
		if b.MinimumRole != "" && !validBindingRole(b.MinimumRole) {
			return errors.New("invalid upstream minimum role")
		}
		u, e := url.Parse(b.Endpoint)
		if len(b.AllowedTools) < 1 || len(b.AllowedTools) > 128 {
			return errors.New("exact upstream tool allowlist required")
		}
		seen := map[string]bool{}
		for _, name := range b.AllowedTools {
			if !catalogToolName.MatchString(name) || seen[name] {
				return errors.New("invalid upstream tool allowlist")
			}
			seen[name] = true
		}
		if !tenantName.MatchString(b.OwnerOrganization) || ref == "" || e != nil || u.Scheme != "https" || u.Host == "" || u.User != nil || u.Fragment != "" || u.RawQuery != "" {
			return errors.New("invalid exact upstream binding")
		}
	}

	return nil
}

type upstreamTransport struct {
	base  http.RoundTripper
	token string
}

func (t upstreamTransport) RoundTrip(req *http.Request) (*http.Response, error) {
	copy := req.Clone(req.Context())
	copy.Header = req.Header.Clone()
	copy.Header.Set("Authorization", "Bearer "+t.token)
	return t.base.RoundTrip(copy)
}

type invocationRequest struct {
	Server    string         `json:"serverRef"`
	Revision  string         `json:"revisionRef"`
	Tool      string         `json:"toolName"`
	Arguments map[string]any `json:"arguments"`
}

func (r *Runtime) invokeCatalog(ctx context.Context, req *http.Request, p Principal) (any, error) {
	var in invocationRequest
	if e := decode(req, &in); e != nil {
		return nil, e
	}
	if len(req.Header.Values("X-8i-Invocation")) > 0 {
		return r.invokeInstalled(ctx, req, p, in)
	}
	var definitionRaw, toolRaw []byte
	var owner string
	e := r.s.db.QueryRowContext(ctx, `SELECT v.definition,t,h.owner_org FROM eighti.catalog_heads h JOIN eighti.catalog_revisions v USING(owner_org,server_ref,revision_ref) JOIN eighti.catalog_audiences a USING(owner_org,server_ref,revision_ref) CROSS JOIN LATERAL jsonb_array_elements(v.tools) t WHERE a.audience_org=$1 AND h.server_ref=$2 AND h.revision_ref=$3 AND t->>'name'=$4 AND h.active AND NOT v.revoked`, p.Organization, in.Server, in.Revision, in.Tool).Scan(&definitionRaw, &toolRaw, &owner)
	if e != nil {
		return nil, fail(404, "publication_unavailable")
	}
	var definition struct {
		Class    string `json:"class"`
		Endpoint string `json:"endpoint"`
		Protocol string `json:"protocol"`
		Binding  string `json:"bindingRef"`
		AuthMode string `json:"authMode"`
	}
	var tool CatalogTool
	if json.Unmarshal(definitionRaw, &definition) != nil || json.Unmarshal(toolRaw, &tool) != nil {
		return nil, fail(503, "publication_invalid")
	}
	if err := validateCatalogArguments(tool, in); err != nil {
		return nil, err
	}
	// Meta operations must pass the local plan and grant checks, even for old revisions.
	if definition.Class == "integration.mcp.meta" {
		return nil, fail(403, "upstream_binding_denied")
	}
	bindings := r.upstreams
	if r.upstreamFile != "" {
		bindings, e = loadUpstreams(r.upstreamFile)
		if e != nil {
			return nil, fail(503, "upstream_binding_unavailable")
		}
	}
	binding, ok := bindings[definition.Binding]
	if !ok || binding.OwnerOrganization != owner || binding.Endpoint != definition.Endpoint || !strings.HasPrefix(definition.Class, "integration.mcp.") || definition.Protocol != "streamable-http" || definition.AuthMode != "binding-reference" {
		return nil, fail(403, "upstream_binding_denied")
	}
	minimum := binding.MinimumRole
	if minimum == "" {
		minimum = "operator"
	}
	ranks := map[string]int{"viewer": 0, "operator": 1, "admin": 2}
	if !validBindingRole(p.Role) || ranks[p.Role] < ranks[minimum] {
		return nil, fail(403, "upstream_role_denied")
	}
	allowed := false
	for _, name := range binding.AllowedTools {
		if name == tool.UpstreamName {
			allowed = true
		}
	}
	if !allowed {
		return nil, fail(403, "upstream_tool_denied")
	}
	path := binding.TokenFile
	if binding.PrincipalTokens != nil {
		path = binding.PrincipalTokens[p.Organization][p.Subject]
		if path == "" {
			return nil, fail(403, "upstream_binding_denied")
		}
	}
	token, e := privateUpstreamToken(path)
	if e != nil {
		return nil, fail(503, "upstream_identity_unavailable")
	}

	return callUpstream(ctx, in, tool, binding, token)
}
func validateCatalogArguments(tool CatalogTool, in invocationRequest) error {
	c := newCatalogCompiler()
	if !localSchema(tool.InputSchema) || c.AddResource("urn:eighti:arguments", tool.InputSchema) != nil {
		return fail(503, "publication_invalid")
	}
	compiled, e := c.Compile("urn:eighti:arguments")
	if e != nil {
		return fail(503, "publication_invalid")
	}
	if compiled.Validate(in.Arguments) != nil {
		return fail(400, "invalid_tool_arguments")
	}
	return nil
}
func callUpstream(ctx context.Context, in invocationRequest, tool CatalogTool, binding UpstreamBinding, token string) (any, error) {
	transport := http.DefaultTransport.(*http.Transport).Clone()
	transport.TLSClientConfig = &tls.Config{MinVersion: tls.VersionTLS12}
	if binding.CAFile != "" {
		raw, e := os.ReadFile(binding.CAFile)
		pool, e2 := x509.SystemCertPool()
		if e2 != nil {
			pool = x509.NewCertPool()
		}
		if e != nil || !pool.AppendCertsFromPEM(raw) {
			return nil, fail(503, "upstream_trust_unavailable")
		}
		transport.TLSClientConfig.RootCAs = pool
	}
	defer transport.CloseIdleConnections()
	client := &http.Client{Transport: upstreamTransport{transport, token}, Timeout: 10 * time.Second, CheckRedirect: func(*http.Request, []*http.Request) error { return http.ErrUseLastResponse }}
	ctx, cancel := context.WithTimeout(ctx, 15*time.Second)
	defer cancel()
	session, e := mcp.NewClient(&mcp.Implementation{Name: "8i-catalog", Version: "0.1.0"}, nil).Connect(ctx, &mcp.StreamableClientTransport{Endpoint: binding.Endpoint, HTTPClient: client, DisableStandaloneSSE: true}, nil)
	if e != nil {
		return nil, fail(502, "upstream_unavailable")
	}
	defer session.Close()
	name := tool.UpstreamName
	if name == "" {
		name = in.Tool
	}
	result, e := session.CallTool(ctx, &mcp.CallToolParams{Name: name, Arguments: in.Arguments})
	if e != nil {
		return nil, fail(502, "upstream_call_failed")
	}
	encoded, e := json.Marshal(result)
	if e != nil {
		return nil, fail(502, "upstream_response_invalid")
	}
	var sanitized any
	if json.Unmarshal(encoded, &sanitized) != nil {
		return nil, fail(502, "upstream_response_invalid")
	}
	return map[string]any{"serverRef": in.Server, "revisionRef": in.Revision, "toolName": in.Tool, "upstreamResult": redactCredential(sanitized, token)}, nil
}

func redactCredential(value any, secret string) any {
	switch v := value.(type) {
	case string:
		return strings.ReplaceAll(v, secret, "[REDACTED]")
	case []any:
		for i := range v {
			v[i] = redactCredential(v[i], secret)
		}
		return v
	case map[string]any:
		out := map[string]any{}
		for key, value := range v {
			out[strings.ReplaceAll(key, secret, "[REDACTED]")] = redactCredential(value, secret)
		}
		return out
	default:
		return value
	}
}

func openPrivateUpstreamToken(path string) (*os.File, error) {
	fd, e := syscall.Open(path, syscall.O_RDONLY|syscall.O_NOFOLLOW|syscall.O_NONBLOCK|syscall.O_CLOEXEC, 0)
	if e != nil {
		return nil, errors.New("upstream custody unavailable")
	}
	file := os.NewFile(uintptr(fd), path)
	info, e := file.Stat()
	if e != nil || !info.Mode().IsRegular() || info.Mode().Perm()&0077 != 0 || info.Size() > 16384 {
		file.Close()
		return nil, errors.New("unsafe upstream custody")
	}
	owner, ok := info.Sys().(*syscall.Stat_t)
	if !ok || owner.Uid != uint32(os.Geteuid()) {
		file.Close()
		return nil, errors.New("upstream custody owner mismatch")
	}
	return file, nil
}
func readOpenedUpstreamToken(file *os.File) (string, error) {
	raw, e := io.ReadAll(io.LimitReader(file, 16385))
	token := strings.TrimSpace(string(raw))
	if e != nil || len(raw) > 16384 || token == "" || strings.ContainsAny(token, "\r\n\x00") {
		return "", errors.New("invalid upstream custody")
	}
	return token, nil
}
func privateUpstreamToken(path string) (string, error) {
	file, e := openPrivateUpstreamToken(path)
	if e != nil {
		return "", e
	}
	defer file.Close()
	return readOpenedUpstreamToken(file)
}

func validBindingRole(role string) bool {
	return role == "viewer" || role == "operator" || role == "admin"
}
