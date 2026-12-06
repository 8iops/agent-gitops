package eighti

import (
	"context"
	"crypto/tls"
	"crypto/x509"
	"encoding/json"
	"errors"
	"github.com/modelcontextprotocol/go-sdk/mcp"
	"net/http"
	"net/url"
	"os"
	"strings"
	"time"
)

// UpstreamBinding is customer-owned custody configuration. References and HTTPS
// endpoints are non-secret; token file bytes are read fresh for every invocation.
type UpstreamBinding struct {
	Endpoint  string `json:"endpoint"`
	TokenFile string `json:"tokenFile"`
	CAFile    string `json:"caFile,omitempty"`
}

func (r *Runtime) ConfigureUpstreams(bindings map[string]UpstreamBinding) error {
	for ref, b := range bindings {
		u, e := url.Parse(b.Endpoint)
		if ref == "" || e != nil || u.Scheme != "https" || u.Host == "" || u.User != nil || u.Fragment != "" || u.RawQuery != "" || b.TokenFile == "" {
			return errors.New("invalid exact upstream binding")
		}
	}
	r.upstreams = bindings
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
func (r *Runtime) invokeCatalog(ctx context.Context, req *http.Request, p Principal) (any, error) {
	var in struct {
		Server    string         `json:"serverRef"`
		Revision  string         `json:"revisionRef"`
		Tool      string         `json:"toolName"`
		Arguments map[string]any `json:"arguments"`
	}
	if e := decode(req, &in); e != nil {
		return nil, e
	}
	var definitionRaw, toolRaw []byte
	e := r.s.db.QueryRowContext(ctx, `SELECT revision_definition,tool_definition FROM bifurcate.active_mcp_catalog WHERE audience_org_ref=$1 AND server_ref=$2 AND revision_ref=$3 AND tool_name=$4`, p.Organization, in.Server, in.Revision, in.Tool).Scan(&definitionRaw, &toolRaw)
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
	var tool struct {
		UpstreamName string `json:"upstreamName"`
	}
	if json.Unmarshal(definitionRaw, &definition) != nil || json.Unmarshal(toolRaw, &tool) != nil {
		return nil, fail(503, "publication_invalid")
	}
	binding, ok := r.upstreams[definition.Binding]
	if !ok || binding.Endpoint != definition.Endpoint || !strings.HasPrefix(definition.Class, "integration.mcp.") || definition.Protocol != "streamable-http" || definition.AuthMode != "binding-reference" {
		return nil, fail(403, "upstream_binding_denied")
	}
	info, e := os.Stat(binding.TokenFile)
	if e != nil || !info.Mode().IsRegular() || info.Mode().Perm()&0077 != 0 || info.Size() > 16384 {
		return nil, fail(503, "upstream_identity_unavailable")
	}
	raw, e := os.ReadFile(binding.TokenFile)
	token := strings.TrimSpace(string(raw))
	if e != nil || token == "" || strings.ContainsAny(token, "\r\n") {
		return nil, fail(503, "upstream_identity_unavailable")
	}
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
