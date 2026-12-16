//go:build linux || darwin

package main

import (
	"context"
	eighti "github.com/8iops/agent-gitops/runtime/8i"
	"net"
	"net/http"
	"os"
	"strings"
	"testing"
	"time"
)

type verified struct{ p eighti.Principal }

func (v verified) Authenticate(context.Context, string) (eighti.Principal, error) { return v.p, nil }

func TestPrivateService(t *testing.T) {
	dir, err := os.MkdirTemp("/tmp", "worker-")
	if err != nil {
		t.Fatal(err)
	}
	defer os.RemoveAll(dir)
	for _, name := range []string{"state", "consumer", "provider"} {
		if err := os.Mkdir(dir+"/"+name, 0700); err != nil {
			t.Fatal(err)
		}
	}
	env := map[string]string{"ENABLED": "true", "TENANT": "org", "NAMESPACE": "workers", "AUDIENCE": "eighti-managed-event", "ISSUER": "https://issuer.test", "RESOLVER": "https://resolver.test", "LISTEN": dir + "/consumer/event.sock", "PROVIDER": dir + "/provider/executor.sock", "STATE": dir + "/state"}
	get := func(s string) string { return env[strings.TrimPrefix(s, "EIGHTI_MANAGED_")] }
	c, err := load(get)
	if err != nil {
		t.Fatal(err)
	}
	for k, v := range map[string]string{"ENABLED": "", "NAMESPACE": "bad:ns", "TENANT": "", "AUDIENCE": "authenticated", "LISTEN": ":8080", "PROVIDER": c.listen, "STATE": "../state"} {
		old := env[k]
		env[k] = v
		if _, err := load(get); err == nil {
			t.Fatal(k)
		}
		env[k] = old
	}
	p := eighti.Principal{Subject: "system:serviceaccount:workers:alpha", Organization: "org", Role: "operator"}
	ctx, cancel := context.WithCancel(context.Background())
	defer cancel()
	for _, bad := range []eighti.Principal{{Subject: "person", Organization: "org", Role: "operator"}, {Subject: "system:serviceaccount:elsewhere:alpha", Organization: "org", Role: "operator"}, {Subject: p.Subject, Organization: "other", Role: "operator"}, {Subject: p.Subject, Organization: "org", Role: "admin"}} {
		if _, err := (workloads{verified{bad}, c}).Authenticate(ctx, "fixture"); err == nil {
			t.Fatal("unexpected subject admitted")
		}
	}
	ln, err := net.Listen("unix", c.provider)
	if err != nil {
		t.Fatal(err)
	}
	defer ln.Close()
	if err := os.Chmod(c.provider, 0600); err != nil {
		t.Fatal(err)
	}
	done := make(chan error, 1)
	go func() { done <- serve(ctx, c, verified{p}) }()
	for i := 0; i < 200; i++ {
		if x, err := os.Stat(c.listen); err == nil && x.Mode().Perm() == 0600 {
			break
		}
		time.Sleep(5 * time.Millisecond)
	}
	client := &http.Client{Timeout: time.Second, Transport: &http.Transport{DialContext: func(ctx context.Context, _, _ string) (net.Conn, error) {
		return (&net.Dialer{}).DialContext(ctx, "unix", c.listen)
	}}}
	defer client.CloseIdleConnections()
	for path, want := range map[string]int{"/internal/managed-agent-event": 400, "/v1/meta/operations": 404, "/mcp": 404} {
		req, _ := http.NewRequest("POST", "http://worker"+path, strings.NewReader("{}"))
		req.Header.Set("Authorization", "Bearer test")
		res, err := client.Do(req)
		if err != nil {
			t.Fatal(err)
		}
		res.Body.Close()
		if res.StatusCode != want {
			t.Fatalf("route %s: %d", path, res.StatusCode)
		}
	}
	cancel()
	if err := <-done; err != nil {
		t.Fatal(err)
	}
}
