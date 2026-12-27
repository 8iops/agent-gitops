// The Catalog entry forwards only the selected workspace's published HTTP surface.
package main

import (
	"bytes"
	"context"
	"crypto/tls"
	"io"
	"log"
	"net"
	"net/http"
	"time"
)

var workspace string // Set at build time by Catalog. No tenant or backend flags.

func transport(slot string) *http.Transport {
	return &http.Transport{
		DialContext:            (&net.Dialer{Timeout: 3 * time.Second}).DialContext,
		TLSClientConfig:        &tls.Config{MinVersion: tls.VersionTLS12, ServerName: "merchant-mcp-" + slot + ".re8ch.com"},
		TLSHandshakeTimeout:    4 * time.Second,
		DisableKeepAlives:      true,
		DisableCompression:     true,
		MaxResponseHeaderBytes: 32768,
	}
}

func allowed(method, path string) bool {
	switch method + " " + path {
	case "GET /.well-known/oauth-protected-resource/mcp", "GET /openapi.json", "GET /livez",
		"POST /mcp", "GET /v1/observe", "POST /v1/open", "POST /v1/home":
		return true
	}
	return false
}

func entry(slot string, backend http.RoundTripper) http.Handler {
	if slot != "a" && slot != "b" {
		panic("invalid merchant workspace")
	}
	target := "https://merchant-mcp-" + slot + ".re8ch-default.svc.cluster.local:8787"
	inflight := make(chan struct{}, 24)
	return http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		w.Header().Set("Cache-Control", "no-store")
		if !allowed(r.Method, r.RequestURI) || r.URL.IsAbs() || r.URL.Path != r.RequestURI {
			w.WriteHeader(404)
			return
		}
		select {
		case inflight <- struct{}{}:
			defer func() { <-inflight }()
		default:
			w.WriteHeader(503)
			return
		}
		body, err := io.ReadAll(http.MaxBytesReader(w, r.Body, 32768))
		if err != nil || (r.Method == "GET" && len(body) > 0) {
			w.WriteHeader(400)
			return
		}
		ctx, cancel := context.WithTimeout(r.Context(), 32*time.Second)
		defer cancel()
		req, err := http.NewRequestWithContext(ctx, r.Method, target+r.URL.Path, bytes.NewReader(body))
		if err != nil {
			w.WriteHeader(500)
			return
		}
		for _, key := range []string{"Authorization", "Content-Type", "Accept", "Origin", "Mcp-Protocol-Version", "X-Re8ch-Tenant"} {
			values := r.Header.Values(key)
			if len(values) > 1 {
				w.WriteHeader(400)
				return
			}
			if len(values) == 1 {
				req.Header.Set(key, values[0])
			}
		}
		// RoundTrip does not follow redirects. Never retry a committed operation.
		resp, err := backend.RoundTrip(req)
		if err != nil {
			w.WriteHeader(502)
			return
		}
		defer resp.Body.Close()
		if resp.StatusCode < 200 || resp.StatusCode >= 300 && resp.StatusCode < 400 {
			w.WriteHeader(502)
			return
		}
		payload, err := io.ReadAll(io.LimitReader(resp.Body, 262145))
		if err != nil || len(payload) > 262144 {
			w.WriteHeader(502)
			return
		}
		for _, key := range []string{"Content-Type", "WWW-Authenticate", "Mcp-Protocol-Version", "Allow"} {
			if v := resp.Header.Get(key); v != "" {
				w.Header().Set(key, v)
			}
		}
		w.WriteHeader(resp.StatusCode)
		_, _ = w.Write(payload)
	})
}

func main() {
	server := http.Server{Addr: ":8787", Handler: entry(workspace, transport(workspace)), ReadHeaderTimeout: 5 * time.Second, ReadTimeout: 8 * time.Second, WriteTimeout: 42 * time.Second, IdleTimeout: 30 * time.Second, MaxHeaderBytes: 32768}
	log.Fatal(server.ListenAndServe())
}
