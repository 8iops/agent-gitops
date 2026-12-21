package main

import (
	"encoding/json"
	"net/http"
	"strings"

	"github.com/8iops/agent-gitops/runtime/8i/catalogadapter"
)

const pluginHost = "tools.service.re8ch.com"
const pluginPath = "/8iops/mcp"
const metadataPath = "/.well-known/oauth-protected-resource" + pluginPath

// Keep discovery on the same resource as the authenticated POST. The
// cluster-only transport path is never exposed on this listener.
func pluginResource(native, directory http.Handler) http.Handler {
	return http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		if !strings.EqualFold(r.Host, pluginHost) && !strings.EqualFold(r.Host, pluginHost+":443") {
			native.ServeHTTP(w, r)
			return
		}
		w.Header().Set("Cache-Control", "no-store")
		switch r.URL.RequestURI() {
		case metadataPath:
			if r.Method != http.MethodGet && r.Method != http.MethodHead {
				w.Header().Set("Allow", "GET, HEAD")
				w.WriteHeader(http.StatusMethodNotAllowed)
				return
			}
			w.Header().Set("Content-Type", "application/json")
			if r.Method == http.MethodGet {
				_ = json.NewEncoder(w).Encode(map[string]any{
					"resource":                 "https://" + pluginHost + pluginPath,
					"authorization_servers":    []string{"https://db-rw.re8ch.com/auth/v1"},
					"bearer_methods_supported": []string{"header"},
					"scopes_supported":         []string{"openid", "profile", "email"},
				})
			}
		case pluginPath:
			req := r.Clone(r.Context())
			req.URL.Path = catalogadapter.ShadowPath
			req.RequestURI = catalogadapter.ShadowPath
			directory.ServeHTTP(challengeWriter{w}, req)
		default:
			http.NotFound(w, r)
		}
	})
}

type challengeWriter struct{ http.ResponseWriter }

func (w challengeWriter) Unwrap() http.ResponseWriter { return w.ResponseWriter }
func (w challengeWriter) WriteHeader(status int) {
	if status == http.StatusUnauthorized {
		w.Header().Set("WWW-Authenticate", `Bearer resource_metadata="https://`+pluginHost+metadataPath+`"`)
	}
	w.ResponseWriter.WriteHeader(status)
}
