package catalogadapter

import (
	"bytes"
	"context"
	"crypto/tls"
	"encoding/json"
	"errors"
	"io"
	"net/http"
	"os"
	"strings"
	"time"

	eighti "github.com/8iops/agent-gitops/runtime/8i"
	"github.com/modelcontextprotocol/go-sdk/mcp"
)

const ShadowPath = "/internal/mcp/8i"
const invocationURL = "https://eighti-invocation.tenant-infrastructure.svc:19451/v1/invocation-tokens"
const issuerName = "eighti-invocation.re8ch.com"

var denied = errors.New("directory invocation unavailable")

type readProvider interface {
	Grants(context.Context, eighti.Principal) ([]eighti.DirectoryGrant, error)
	Read(context.Context, eighti.Principal, eighti.DirectoryGrant, string) (string, error)
}

type delegate func(context.Context, eighti.Principal, eighti.DirectoryGrant, string) (string, error)

func invocationClient() *http.Client {
	// Connect only to the internal service. Verify the public certificate identity
	// and never send either credential through a redirect or an environment proxy.
	return &http.Client{Timeout: 8 * time.Second, CheckRedirect: func(*http.Request, []*http.Request) error { return http.ErrUseLastResponse },
		Transport: &http.Transport{TLSClientConfig: &tls.Config{ServerName: issuerName, MinVersion: tls.VersionTLS12}}}
}

func ShadowHandler(auth eighti.Authenticator, provider *eighti.ShadowReads) http.Handler {
	client := invocationClient()
	return shadowHandler(auth, provider, func(ctx context.Context, p eighti.Principal, g eighti.DirectoryGrant, user string) (string, error) {
		// The projected installation token rotates independently of this process.
		raw, err := os.ReadFile("/var/run/eighti/identity/token")
		if err != nil {
			return "", denied
		}
		return exchange(ctx, client, p, g, user, strings.TrimSpace(string(raw)))
	})
}

func exchange(ctx context.Context, client *http.Client, p eighti.Principal, g eighti.DirectoryGrant, user, installation string) (string, error) {
	if installation == "" || user == "" || installation == user {
		return "", denied
	}
	body, err := json.Marshal(map[string]any{
		"subject": p.Subject, "subjectToken": user, "activeOrgRef": p.Organization, "toolRef": g.Tool,
		"bindingRef": g.Binding, "audience": g.Audience, "scopes": []string{g.Scope}, "maxTtlSeconds": 300,
	})
	if err != nil {
		return "", denied
	}
	req, err := http.NewRequestWithContext(ctx, http.MethodPost, invocationURL, bytes.NewReader(body))
	if err != nil {
		return "", denied
	}
	req.Header.Set("Authorization", "Bearer "+installation)
	req.Header.Set("Content-Type", "application/json")
	resp, err := client.Do(req)
	if err != nil {
		return "", denied
	}
	defer resp.Body.Close()
	var result struct {
		Token string `json:"accessToken"`
	}
	data, err := io.ReadAll(io.LimitReader(resp.Body, 65537))
	if err != nil || len(data) > 65536 || resp.StatusCode != 200 || json.Unmarshal(data, &result) != nil || result.Token == "" {
		return "", denied
	}
	return result.Token, nil
}

func shadowHandler(auth eighti.Authenticator, provider readProvider, issue delegate) http.Handler {
	return http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		w.Header().Set("Cache-Control", "no-store")
		if r.URL.RequestURI() != ShadowPath {
			http.NotFound(w, r)
			return
		}
		if r.Method != http.MethodPost {
			w.Header().Set("Allow", "POST")
			w.WriteHeader(405)
			return
		}
		if len(r.Header.Values("Origin")) != 0 {
			w.WriteHeader(403)
			return
		}
		ctx, cancel := context.WithTimeout(r.Context(), 20*time.Second)
		defer cancel()
		p, token, ok := activeIdentity(ctx, w, r, auth)
		if !ok {
			return
		}
		grants, err := provider.Grants(ctx, p)
		if err != nil {
			w.WriteHeader(403)
			return
		}
		server := mcp.NewServer(&mcp.Implementation{Name: "8i Directory", Version: "1"}, nil)
		for _, g := range grants {
			description := "List agents in the active organization"
			if g.Name == "oas_list_catalog" {
				description = "List tools in the active organization"
			}
			mcp.AddTool(server, &mcp.Tool{Name: g.Name, Description: description, Annotations: &mcp.ToolAnnotations{ReadOnlyHint: true}},
				func(ctx context.Context, _ *mcp.CallToolRequest, _ struct{}) (*mcp.CallToolResult, any, error) {
					raw, err := issue(ctx, p, g, token)
					if err != nil {
						return nil, nil, denied
					}
					result, err := provider.Read(ctx, p, g, raw)
					if err != nil {
						return nil, nil, denied
					}
					return &mcp.CallToolResult{Content: []mcp.Content{&mcp.TextContent{Text: result}}}, nil, nil
				})
		}
		// No transport or tool snapshot is shared across users or requests.
		handler := mcp.NewStreamableHTTPHandler(func(*http.Request) *mcp.Server { return server },
			&mcp.StreamableHTTPOptions{Stateless: true, JSONResponse: true})
		r.Body = http.MaxBytesReader(w, r.Body, 65536)
		handler.ServeHTTP(w, r.WithContext(ctx))
	})
}
