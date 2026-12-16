//go:build linux || darwin

package eighti

import (
	"bytes"
	"context"
	"crypto/sha256"
	"encoding/json"
	"fmt"
	"net"
	"net/http"
	"net/http/httptest"
	"os"
	"strings"
	"sync/atomic"
	"testing"
	"time"
)

func TestManagedLocalAdmission(t *testing.T) {
	dir, err := os.MkdirTemp("/tmp", "eighti-")
	if err != nil {
		t.Fatal(err)
	}
	defer os.RemoveAll(dir)
	socket := dir + "/provider.sock"
	ln, err := net.Listen("unix", socket)
	if err != nil {
		t.Fatal(err)
	}
	now := time.Now().UTC()
	bound := now.Add(10 * time.Minute)
	target := ManagedTarget{"tenant", "alpha", "user", "aaaaaaaa-1111-2222-3333-aaaaaaaaaaaa", "sandbox", 1}
	updated := "2026-01-01T00:00:00Z"
	hash := sha256.Sum256([]byte("alpha\x1fjob\x1f" + updated))
	e := ManagedEnvelope{ID: fmt.Sprintf("codex-%x", hash[:20]), Task: "job", Repository: "example/product", Commit: strings.Repeat("c", 40), URL: "https://github.com/example/product/issues/7"}
	a := ManagedAuthority{Grant: target, Live: target, Claim: target, Channel: "alpha", WorkerSubject: "pump", ClaimedBy: "alpha", SourceUpdatedAt: updated, AuthorizationID: "aaaaaaaa-1111-2222-3333-bbbbbbbbbbbb", SessionID: "session", ClaimRevision: 2, Envelope: e, LeaseUntil: bound, GrantUntil: bound, SessionUntil: bound, ModelUntil: bound, BudgetUntil: bound}
	var submits atomic.Int32
	srv := http.Server{Handler: http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		var msg managedDispatch
		if json.NewDecoder(r.Body).Decode(&msg) != nil || msg.Authority.Grant != target || msg.Deadline.After(bound) {
			w.WriteHeader(400)
			return
		}
		if msg.Action == "submit" {
			submits.Add(1)
			w.WriteHeader(503)
			return
		}
		env, _ := json.Marshal(e)
		runtime := target.RuntimeUID
		if msg.Action == "result" {
			runtime = "another"
		}
		json.NewEncoder(w).Encode(map[string]any{"state": "running", "eventId": e.ID, "taskRef": "job", "claimRevision": 2, "authorizationId": a.AuthorizationID, "runtimeUID": runtime, "sourceRevision": e.Commit, "eventSHA": fmt.Sprintf("%x", sha256.Sum256([]byte(e.ID))), "envelopeSHA": fmt.Sprintf("%x", sha256.Sum256(env))})
	})}
	go srv.Serve(ln)
	defer srv.Close()
	auth := &managedFixture{p: Principal{Subject: "pump", Organization: "tenant", Role: "operator"}}
	open := func() *LocalManagedBackend {
		b, err := NewLocalManagedBackend(dir, socket)
		if err != nil {
			t.Fatal(err)
		}
		return b
	}
	b := open()
	project := func(prev, next *ManagedAuthority) error { return b.Project("tenant", "alpha", "job", prev, next) }
	call := func(action string, want int) {
		in := ManagedEvent{action, "alpha", "job", 2, e}
		body, _ := json.Marshal(in)
		r := httptest.NewRequest("POST", "/internal/managed-agent-event", bytes.NewReader(body))
		r.Header.Set("Authorization", "Bearer test")
		w := httptest.NewRecorder()
		ManagedEventHandler(auth, b).ServeHTTP(w, r)
		if w.Code != want {
			t.Fatalf("action %s: got %d want %d", action, w.Code, want)
		}
	}
	call("submit", 403)
	if err := project(nil, &a); err != nil {
		t.Fatal(err)
	}
	if project(nil, &a) == nil {
		t.Fatal("accepted duplicate authority creation")
	}
	call("submit", 503)
	b = open()
	call("submit", 200)
	call("result", 503)
	expired := a
	expired.ModelUntil = now
	if err := project(&a, &expired); err != nil {
		t.Fatal(err)
	}
	if project(&a, &a) == nil {
		t.Fatal("stale projection")
	}
	if _, err := b.Execute(context.Background(), a, "submit", bound); err == nil {
		t.Fatal("stale execution")
	}
	call("submit", 403)
	call("status", 200)
	if submits.Load() != 1 {
		t.Fatal("replayed lost submission")
	}
	if err := project(&expired, nil); err != nil {
		t.Fatal(err)
	}
	call("status", 403)
}
