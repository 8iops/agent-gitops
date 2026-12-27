// merchant-mcp serves a single workspace from a private Stagehand sidecar.
package main

import (
	"context"
	"crypto/tls"
	"encoding/json"
	"errors"
	"log"
	"net/http"
	"net/url"
	"os"
	"strings"
	"time"

	eighti "github.com/8iops/agent-gitops/runtime/8i"
	"github.com/modelcontextprotocol/go-sdk/mcp"
)

const metadata = "/.well-known/oauth-protected-resource/mcp"

type config struct {
	workspace, subject, origin, issuer, tenant, invocation string
}

func (c config) handler(auth eighti.Authenticator, backend *http.Client) (http.Handler, error) {
	u, err := url.Parse(c.origin)
	if c.tenant != "re8ch" || err != nil || u.Scheme != "https" || u.Hostname() == "" || c.origin != "https://"+u.Host || c.workspace != "A" && c.workspace != "B" || strings.TrimSpace(c.subject) == "" || auth == nil || backend == nil {
		return nil, errors.New("exact HTTPS origin, identity and A or B workspace required")
	}
	s := mcp.NewServer(&mcp.Implementation{Name: "merchant-" + strings.ToLower(c.workspace), Version: "1.0.0"}, nil)
	for action, description := range actions {
		no, external := false, action == "open"
		tool := &mcp.Tool{
			Name:        "merchant_" + strings.ToLower(c.workspace) + "_" + action,
			Description: "Workspace " + c.workspace + ". " + description,
			InputSchema: map[string]any{"type": "object", "additionalProperties": false, "properties": map[string]any{}},
			Annotations: &mcp.ToolAnnotations{ReadOnlyHint: action == "observe", DestructiveHint: &no, OpenWorldHint: &external},
		}
		mcp.AddTool(s, tool, func(ctx context.Context, _ *mcp.CallToolRequest, _ struct{}) (*mcp.CallToolResult, any, error) {
			result, err := invoke(ctx, backend, c.workspace, action)
			if err != nil {
				return nil, nil, err
			}
			return &mcp.CallToolResult{Content: []mcp.Content{&mcp.TextContent{Text: string(result)}}, StructuredContent: result}, nil, nil
		})
	}
	rpc := mcp.NewStreamableHTTPHandler(func(*http.Request) *mcp.Server { return s }, &mcp.StreamableHTTPOptions{Stateless: true, JSONResponse: true})
	mux := http.NewServeMux()
	mux.HandleFunc("GET /livez", func(w http.ResponseWriter, _ *http.Request) { w.WriteHeader(204) })
	mux.HandleFunc("GET "+metadata, func(w http.ResponseWriter, _ *http.Request) {
		w.Header().Set("Cache-Control", "no-store")
		eighti.JSON(w, map[string]any{"resource": c.origin + "/mcp", "resource_name": "Merchant " + c.workspace,
			"authorization_servers": []string{c.issuer}, "bearer_methods_supported": []string{"header"}, "scopes_supported": []string{"openid", "profile", "email"}})
	})
	mux.HandleFunc("/mcp", func(w http.ResponseWriter, r *http.Request) {
		w.Header().Set("Cache-Control", "no-store")
		if len(r.Header.Values("Origin")) > 1 || r.Header.Get("Origin") != "" && r.Header.Get("Origin") != c.origin {
			http.Error(w, "origin denied", 403)
			return
		}
		token, ok := strings.CutPrefix(r.Header.Get("Authorization"), "Bearer ")
		var p eighti.Principal
		err := errors.New("identity required")
		if ok && token != "" && len(token) <= 16384 && len(r.Header.Values("Authorization")) == 1 {
			ctx, cancel := context.WithTimeout(r.Context(), 6*time.Second)
			p, err = auth.Authenticate(ctx, token)
			cancel()
		}
		if err != nil {
			w.Header().Set("WWW-Authenticate", "Bearer resource_metadata=\""+c.origin+metadata+"\"")
			http.Error(w, "identity required", 401)
			return
		}
		tenant := r.Header.Get("X-RE8CH-Tenant")
		if p.Subject != c.subject || p.Organization != c.tenant || p.Role != "admin" || len(r.Header.Values("X-RE8CH-Tenant")) > 1 || tenant != "" && tenant != p.Organization {
			http.Error(w, "workspace denied", 403)
			return
		}
		r.Body = http.MaxBytesReader(w, r.Body, 32768)
		rpc.ServeHTTP(w, r)
	})
	if err := c.catalog(mux, backend); err != nil {
		return nil, err
	}
	return mux, nil
}

func main() {
	c := config{os.Getenv("WORKSPACE"), os.Getenv("MERCHANT_SUBJECT"), os.Getenv("MERCHANT_ORIGIN"), os.Getenv("MERCHANT_OIDC_ISSUER"), os.Getenv("MERCHANT_TENANT"), os.Getenv("MERCHANT_INVOCATION_AUTHORITY")}
	if len(os.Args) == 2 && os.Args[1] == "-openapi" {
		u, err := url.Parse(c.origin)
		if err != nil || u.Scheme != "https" || u.Hostname() == "" || c.origin != "https://"+u.Host || c.workspace != "A" && c.workspace != "B" {
			log.Fatal("workspace and origin required")
		}
		if err := json.NewEncoder(os.Stdout).Encode(c.specification()); err != nil {
			log.Fatal("OpenAPI encoding failed")
		}
		return
	}
	ctx, cancel := context.WithTimeout(context.Background(), 15*time.Second)
	defer cancel()
	auth, err := eighti.NewOIDC(ctx, c.issuer, os.Getenv("MERCHANT_OIDC_AUDIENCE"), os.Getenv("MERCHANT_ORGANIZATION_RESOLVER"))
	if err != nil {
		log.Fatal("merchant identity authority unavailable")
	}
	handler, err := c.handler(auth, socketClient("/run/merchant/stagehand.sock"))
	if err != nil {
		log.Fatal(err)
	}
	transport, err := serverTLS(os.Getenv("TLS_CERT_FILE"), os.Getenv("TLS_KEY_FILE"))
	if err != nil {
		log.Fatal("valid TLS certificate and key mounts required")
	}
	server := &http.Server{TLSConfig: transport, Addr: ":8787", Handler: handler, ReadHeaderTimeout: 5 * time.Second, ReadTimeout: 10 * time.Second, WriteTimeout: 35 * time.Second, IdleTimeout: 60 * time.Second, MaxHeaderBytes: 32768}
	if err := server.ListenAndServeTLS("", ""); err != nil && err != http.ErrServerClosed {
		log.Fatal("merchant MCP stopped")
	}
}

var actions = map[string]string{
	"observe": "Read the page category and available launcher actions without page content.",
	"home":    "Return from the merchant login screen to the workspace launcher.",
	"open":    "Click the verified launcher button to reach the merchant login screen.",
}

// Reload projected files at handshake time to follow certificate rotation.
// Invalid or missing mounts never fall back to cleartext.
func serverTLS(certPath, keyPath string) (*tls.Config, error) {
	load := func(*tls.ClientHelloInfo) (*tls.Certificate, error) {
		pair, err := tls.LoadX509KeyPair(certPath, keyPath)
		if err != nil {
			return nil, err
		}
		return &pair, nil
	}
	if _, err := load(nil); err != nil {
		return nil, err
	}
	return &tls.Config{MinVersion: tls.VersionTLS12, GetCertificate: load}, nil
}
