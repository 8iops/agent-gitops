package main

import (
	"context"
	"encoding/json"
	"net/http"
	"os"
	"path/filepath"
	"testing"
	"time"
)

func endpointFixture(t *testing.T) (string, endpointLease) {
	t.Helper()
	p := filepath.Join(t.TempDir(), "endpoint.json")
	v := endpointLease{Host: toolsHost, Port: 443, Addresses: []string{"1.1.1.1"}, Expires: time.Now().Add(time.Minute), Policy: modelPolicy, Resolution: "aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa"}
	raw, _ := json.Marshal(v)
	if os.WriteFile(p, raw, 0600) != nil {
		t.Fatal("write")
	}
	return p, v
}
func TestControlledEndpointRejectsExpiryPrivateDestinationsAndChangedPolicy(t *testing.T) {
	p, v := endpointFixture(t)
	if _, e := loadEndpointOwned(p, time.Now(), uint32(os.Geteuid())); e != nil {
		t.Fatal(e)
	}
	for _, mutate := range []func(*endpointLease){func(v *endpointLease) { v.Expires = time.Now().Add(-time.Second) }, func(v *endpointLease) { v.Expires = time.Now().Add(121 * time.Second) }, func(v *endpointLease) { v.Addresses = []string{"127.0.0.1"} }, func(v *endpointLease) { v.Addresses = []string{"169.254.169.254"} }, func(v *endpointLease) { v.Addresses = []string{"1.1.1.1", "1.1.1.1"} }, func(v *endpointLease) { v.Host = "evil.test" }, func(v *endpointLease) { v.Policy = "other" }} {
		bad := v
		mutate(&bad)
		raw, _ := json.Marshal(bad)
		_ = os.WriteFile(p, raw, 0600)
		if _, e := loadEndpointOwned(p, time.Now(), uint32(os.Geteuid())); e == nil {
			t.Fatal("unsafe endpoint accepted")
		}
	}
	raw, _ := json.Marshal(v)
	_ = os.WriteFile(p, raw, 0644)
	_ = os.Chmod(p, 0644)
	if _, e := loadEndpointOwned(p, time.Now(), uint32(os.Geteuid())); e == nil {
		t.Fatal("broad file mode accepted")
	}
	_ = os.Chmod(p, 0600)
	alias := p + ".alias"
	_ = os.Symlink(p, alias)
	if _, e := loadEndpointOwned(alias, time.Now(), uint32(os.Geteuid())); e == nil {
		t.Fatal("symlink accepted")
	}
}
func TestControlledEndpointRechecksLeaseBeforeEveryRequest(t *testing.T) {
	p, v := endpointFixture(t)
	v.Expires = time.Now().Add(-time.Second)
	raw, _ := json.Marshal(v)
	_ = os.WriteFile(p, raw, 0600)
	transport := &endpointTransport{File: p, Base: &http.Transport{}}
	req, _ := http.NewRequestWithContext(context.Background(), "GET", endpoint, nil)
	if _, e := transport.RoundTrip(req); e == nil {
		t.Fatal("expired lease reached network")
	}
	if _, e := transport.dial(context.Background(), "tcp", "evil.test:443"); e == nil {
		t.Fatal("caller changed TLS destination")
	}
}

func TestControlledEndpointRejectsNonRootProjectionConsumer(t *testing.T) {
	p, _ := endpointFixture(t)
	if os.Geteuid() != 0 {
		if _, e := loadEndpoint(p, time.Now()); e == nil {
			t.Fatal("nonroot projection reader accepted")
		}
	}
}

func TestControlledTransportRejectsSchemeAndHostOverrideBeforeCredentialRead(t *testing.T) {
	tr := &endpointTransport{File: "/missing", Base: &http.Transport{}}
	for _, url := range []string{"http://tools.service.re8ch.com:443/tenant-native/mcp", "https://evil.test/tenant-native/mcp"} {
		r, _ := http.NewRequest("POST", url, nil)
		if _, e := tr.RoundTrip(r); e == nil || e.Error() != "fixed tools HTTPS request required" {
			t.Fatal("unsafe request reached transport", e)
		}
	}
	r, _ := http.NewRequest("POST", endpoint, nil)
	r.Host = "evil.test"
	if _, e := tr.RoundTrip(r); e == nil || e.Error() != "fixed tools HTTPS request required" {
		t.Fatal("Host override reached transport", e)
	}
}
