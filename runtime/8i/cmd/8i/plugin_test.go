package main

import (
	"net/http"
	"net/http/httptest"
	"strings"
	"testing"
)

func TestPluginResourceIsolation(t *testing.T) {
	native := http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) { w.WriteHeader(418) })
	directory := http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		if r.URL.RequestURI() != "/internal/mcp/8i" || r.RequestURI != "/internal/mcp/8i" {
			t.Fatal("wrong target")
		}
		w.WriteHeader(401)
	})
	h := pluginResource(native, directory)
	for _, tt := range []struct {
		method, host, path string
		want               int
	}{
		{"POST", pluginHost, pluginPath, 401}, {"GET", pluginHost, metadataPath, 200},
		{"POST", pluginHost, metadataPath, 405}, {"GET", pluginHost, "/tenant-plugin/mcp", 404},
		{"GET", pluginHost, "/internal/mcp/8i", 404}, {"POST", pluginHost, pluginPath + "?x=1", 404},
		{"POST", pluginHost, "/8iops/%6dcp", 404}, {"POST", "eighti.service.re8ch.com", pluginPath, 418},
		{"GET", "eighti.service.re8ch.com", "/readyz", 418},
	} {
		r := httptest.NewRequest(tt.method, "https://"+tt.host+tt.path, nil)
		w := httptest.NewRecorder()
		h.ServeHTTP(w, r)
		if w.Code != tt.want || r.URL.RequestURI() != tt.path {
			t.Fatalf("%v got %d", tt, w.Code)
		}
		if tt.want == 401 && !strings.Contains(w.Header().Get("WWW-Authenticate"), "https://"+pluginHost+metadataPath) {
			t.Fatal("missing resource metadata")
		}
		if tt.want == 200 && !strings.Contains(w.Body.String(), "https://"+pluginHost+pluginPath) {
			t.Fatal("wrong resource")
		}
	}
}
