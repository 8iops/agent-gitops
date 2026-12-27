package main

import (
	"crypto/x509"
	"io"
	"net/http"
	"net/http/httptest"
	"strings"
	"testing"
)

type hop func(*http.Request) (*http.Response, error)

func (f hop) RoundTrip(r *http.Request) (*http.Response, error) { return f(r) }
func TestPrivateEntry(t *testing.T) {
	for _, slot := range []string{"a", "b"} {
		calls := 0
		test := entry(slot, hop(func(r *http.Request) (*http.Response, error) {
			calls++
			if r.URL.String() != "https://merchant-mcp-"+slot+".re8ch-default.svc.cluster.local:8787/mcp" || r.Header.Get("Cookie") != "" || r.Header.Get("X-Forwarded-Host") != "" || r.Header.Get("Authorization") != "Bearer test" {
				t.Fatal("wrong backend or headers")
			}
			return &http.Response{StatusCode: 409, Header: http.Header{"Set-Cookie": []string{"forbidden"}}, Body: io.NopCloser(strings.NewReader("{}"))}, nil
		}))
		for _, path := range []string{"/mcp", "/mcp?endpoint=https://example.org", "//mcp", "/v1/observe", "/desk", "/challenge", "/agent/open", "/json/version", "/v1/../mcp", "/m%63p"} {
			req := httptest.NewRequest("POST", path, nil)
			req.Host = "other.invalid"
			req.Header.Set("Cookie", "forbidden")
			req.Header.Set("X-Forwarded-Host", "forbidden")
			req.Header.Set("Authorization", "Bearer test")
			w := httptest.NewRecorder()
			test.ServeHTTP(w, req)
			want := 404
			if path == "/mcp" {
				want = 409
			}
			if w.Code != want || w.Header().Get("Set-Cookie") != "" {
				t.Fatalf("%s status %d", path, w.Code)
			}
		}
		if calls != 1 {
			t.Fatal("unexpected dispatch")
		}
	}
}
func TestDenied(t *testing.T) {
	for _, status := range []int{302, 200} {
		proxy := entry("a", hop(func(r *http.Request) (*http.Response, error) {
			return &http.Response{StatusCode: status, Header: http.Header{"Location": []string{"https://example.org"}}, Body: io.NopCloser(strings.NewReader(strings.Repeat("x", 262145)))}, nil
		}))
		for _, tc := range []struct {
			len  int
			dup  bool
			want int
		}{{1, false, 502}, {32769, false, 400}, {1, true, 400}} {
			req := httptest.NewRequest("POST", "/mcp", strings.NewReader(strings.Repeat("x", tc.len)))
			if tc.dup {
				req.Header["Authorization"] = []string{"x", "y"}
			}
			w := httptest.NewRecorder()
			proxy.ServeHTTP(w, req)
			if w.Code != tc.want || w.Header().Get("Location") != "" {
				t.Fatal(w.Code)
			}
		}
	}
}
func TestTLS(t *testing.T) {
	srv := httptest.NewTLSServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) { w.WriteHeader(204) }))
	defer srv.Close()
	tr := transport("a")
	tr.TLSClientConfig.RootCAs = x509.NewCertPool()
	tr.TLSClientConfig.RootCAs.AddCert(srv.Certificate())
	req, _ := http.NewRequest("GET", srv.URL, nil)
	if _, err := tr.RoundTrip(req); err == nil {
		t.Fatal("accepted a certificate for another name")
	}
	tr.TLSClientConfig.ServerName = "example.com"
	if res, err := tr.RoundTrip(req); err != nil {
		t.Fatal(err)
	} else {
		res.Body.Close()
	}
}
