//go:build linux || darwin

package main

import (
	"context"
	"encoding/json"
	"net"
	"net/http"
	"net/http/httptest"
	"os"
	"sync/atomic"
	"testing"
	"time"

	eighti "github.com/8iops/agent-gitops/runtime/8i"
)

type work struct {
	eighti.ManagedBackend
	calls atomic.Int32
}

func (w *work) Execute(context.Context, eighti.ManagedAuthority, string, time.Time) (json.RawMessage, error) {
	w.calls.Add(1)
	return json.RawMessage("{}"), nil
}

func TestLivePermit(t *testing.T) {
	dir, err := os.MkdirTemp("/tmp", "permit-")
	if err != nil {
		t.Fatal(err)
	}
	defer os.RemoveAll(dir)
	file := dir + "/credential"
	if err = os.WriteFile(file, []byte("test-identity"), 0600); err != nil {
		t.Fatal(err)
	}
	deadline := time.Now().Add(time.Minute)
	a := eighti.ManagedAuthority{AuthorizationID: "id", Grant: eighti.ManagedTarget{Tenant: "org", Subject: "user", RuntimeUID: "instance", Sandbox: "vm"}}
	var requests atomic.Int32
	var revokeAt atomic.Int32
	srv := httptest.NewTLSServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		var q query
		if r.Method != "POST" || r.URL.Path != permitPath || r.Header.Get("Authorization") != "Bearer test-identity" || json.NewDecoder(r.Body).Decode(&q) != nil || q != (query{"id", "user", "instance", "vm", "org"}) {
			w.WriteHeader(403)
			return
		}
		if n := requests.Add(1); n >= revokeAt.Load() {
			w.Write([]byte("null"))
			return
		}
		json.NewEncoder(w).Encode(permit{"id", "user", "instance", "vm", "org", "tenant-agent", deadline.Add(time.Hour), deadline})
	}))
	defer srv.Close()
	l, err := net.Listen("unix", dir+"/permit")
	if err != nil {
		t.Fatal(err)
	}
	if err = os.Chmod(dir+"/permit", 0600); err != nil {
		t.Fatal(err)
	}
	s := http.Server{Handler: permitProvider{"org", srv.URL + permitPath, file, srv.Client()}}
	go s.Serve(l)
	defer s.Close()
	base := &work{}
	b := guardedBackend{base, dir + "/permit"}
	check := func(ok bool, n int32) {
		t.Helper()
		out, err := b.Execute(context.Background(), a, "submit", deadline)
		if (err == nil) != ok || (len(out) > 0) != ok || base.calls.Load() != n {
			t.Fatalf("access %v calls %d", err, base.calls.Load())
		}
	}
	revokeAt.Store(4)
	check(true, 1)
	check(false, 2)
	check(false, 2)
	if requests.Load() != 5 {
		t.Fatal("grant cached")
	}
	revokeAt.Store(100)
	a.Grant.Tenant = "foreign"
	check(false, 2)
	if requests.Load() != 5 {
		t.Fatal("cross tenant lookup")
	}
	a.Grant.Tenant = "org"
	if err = os.Chmod(file, 0644); err != nil {
		t.Fatal(err)
	}
	check(false, 2)
	if err = l.Close(); err != nil {
		t.Fatal(err)
	}
	check(false, 2)
}

func TestExactPermit(t *testing.T) {
	deadline := time.Now().Add(time.Minute)
	q := query{"id", "user", "instance", "vm", "org"}
	p := permit{"id", "user", "instance", "vm", "org", "tenant-agent", deadline, deadline}
	if !p.allows(q, deadline) {
		t.Fatal("valid permit")
	}
	for _, ptr := range []*string{&p.AuthorizationID, &p.UserID, &p.RuntimeUID, &p.Sandbox, &p.Tenant, &p.Purpose} {
		old := *ptr
		*ptr = "other"
		if p.allows(q, deadline) {
			t.Fatal("scope mismatch admitted")
		}
		*ptr = old
	}
	if p.allows(q, deadline.Add(time.Second)) || p.allows(q, time.Now().Add(-time.Second)) {
		t.Fatal("bad deadline")
	}
	p.Until = p.Expires.Add(-time.Second)
	if p.allows(q, deadline) {
		t.Fatal("lease outlives grant")
	}
}
