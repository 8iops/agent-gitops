package eighti

import (
	"context"
	"database/sql"
	"encoding/json"
	"net/http"
	"net/http/httptest"
	"os"
	"strings"
	"testing"
	"time"
)

func TestPresenceReferenceIsolation(t *testing.T) {
	a := Principal{Organization: "customer", Subject: "alice"}
	x, e := presenceRef(a, "session-001")
	if e != nil {
		t.Fatal(e)
	}
	y, _ := presenceRef(a, "session-001")
	if x != y {
		t.Fatal("unstable reference")
	}
	for _, p := range []Principal{{Organization: "customer", Subject: "bob"}, {Organization: "other", Subject: "alice"}} {
		y, _ = presenceRef(p, "session-001")
		if x == y {
			t.Fatal("cross-principal collision")
		}
	}
	for _, s := range []string{"short", "new\nline-001", strings.Repeat("a", 257)} {
		if _, e = presenceRef(a, s); e == nil {
			t.Fatal("invalid accepted")
		}
	}
}
func TestPostgreSQLExternalPresenceLifecycle(t *testing.T) {
	dsn := os.Getenv("EIGHTI_TEST_DATABASE_URL")
	if dsn == "" {
		t.Skip("disposable PostgreSQL required")
	}
	db, e := sql.Open("pgx", dsn)
	if e != nil {
		t.Fatal(e)
	}
	defer db.Close()
	var name string
	if e = db.QueryRow("SELECT current_database()").Scan(&name); e != nil || name != "eighti_test" {
		t.Fatal("disposable DB required")
	}
	r, e := Open(context.Background(), dsn)
	if e != nil {
		t.Fatal(e)
	}
	defer r.Close()
	auth := authFunc(func(_ context.Context, token string) (Principal, error) {
		return Principal{Organization: "presence-fixture", Subject: token, Role: "viewer"}, nil
	})
	mux := http.NewServeMux()
	r.routes(mux, auth)
	call := func(path, token, body string) map[string]any {
		req := httptest.NewRequest("POST", path, strings.NewReader(body))
		req.Header.Set("Authorization", "Bearer "+token)
		w := httptest.NewRecorder()
		mux.ServeHTTP(w, req)
		if w.Code != 200 {
			t.Fatalf("%s %d %s", path, w.Code, w.Body)
		}
		var out map[string]any
		json.Unmarshal(w.Body.Bytes(), &out)
		return out["result"].(map[string]any)
	}
	body := `{"sessionRef":"fixture-session-001","displayName":"Fixture","activityCategory":"testing","reportedState":"waiting"}`
	first := call("/v1/presence/upsert", "alice", body)
	second := call("/v1/presence/upsert", "alice", body)
	if first["agentRef"] != second["agentRef"] || first["statusStartedAt"] != second["statusStartedAt"] {
		t.Fatal("heartbeat changed identity or status time")
	}
	var count int
	if e = db.QueryRow(`SELECT count(*) FROM eighti.agent_sessions WHERE session_ref=$1 AND expires_at>now()+interval '9 minutes'`, first["agentRef"]).Scan(&count); e != nil || count != 1 {
		t.Fatal("TTL not renewed", e)
	}
	for _, c := range []struct {
		token string
		ended bool
	}{{"bob", false}, {"alice", true}, {"alice", false}} {
		if v := call("/v1/presence/end", c.token, `{"sessionRef":"fixture-session-001"}`); v["ended"] != c.ended {
			t.Fatal("ownership/idempotency violation", v)
		}
	}
}
func TestActivityValidation(t *testing.T) {
	now := time.Now()
	tool, work, bad := "agent_directory_list", "github:pr:8iops/agent-gitops#1", "free text"
	ok := activityEvent{EventID: "aae_0123456789abcdef0123456789abcdef", Harness: "claude-code", Kind: "tool_call", ToolName: &tool, ActivityCategory: "testing", Outcome: "ok", WorkRef: &work, OccurredAt: now}
	if !validActivity(ok, now) {
		t.Fatal("valid event rejected")
	}
	for _, mutate := range []func(*activityEvent){
		func(e *activityEvent) { e.EventID = "aae_x" },
		func(e *activityEvent) { e.Kind = "chat" },
		func(e *activityEvent) { e.Outcome = "maybe" },
		func(e *activityEvent) { e.WorkRef = &bad },
		func(e *activityEvent) { e.OccurredAt = time.Time{} },
	} {
		e := ok
		mutate(&e)
		if validActivity(e, now) {
			t.Fatal("invalid event accepted", e)
		}
	}
}
func TestPostgreSQLActivityLedger(t *testing.T) {
	dsn := os.Getenv("EIGHTI_TEST_DATABASE_URL")
	if dsn == "" {
		t.Skip("disposable PostgreSQL required")
	}
	r, e := Open(context.Background(), dsn)
	if e != nil {
		t.Fatal(e)
	}
	defer r.Close()
	auth := authFunc(func(_ context.Context, token string) (Principal, error) {
		org := "activity-fixture"
		if token == "mallory" {
			org = "other-fixture"
		}
		return Principal{Organization: org, Subject: token, Role: "viewer"}, nil
	})
	mux := http.NewServeMux()
	r.routes(mux, auth)
	call := func(method, path, token, body string) (int, map[string]any) {
		req := httptest.NewRequest(method, path, strings.NewReader(body))
		req.Header.Set("Authorization", "Bearer "+token)
		w := httptest.NewRecorder()
		mux.ServeHTTP(w, req)
		var out map[string]any
		json.Unmarshal(w.Body.Bytes(), &out)
		res, _ := out["result"].(map[string]any)
		return w.Code, res
	}
	at := time.Now().UTC().Format(time.RFC3339)
	body := `{"sessionRef":"fixture-session-002","events":[{"eventId":"aae_00000000000000000000000000000001","harness":"claude-code","kind":"tool_call","toolName":"agent_directory_list","activityCategory":"testing","outcome":"ok","latencyMs":12,"attemptSeq":1,"workRef":"github:pr:8iops/agent-gitops#1","occurredAt":"` + at + `"}]}`
	if c, v := call("POST", "/v1/activity/record", "alice", body); c != 200 || v["accepted"] != float64(1) {
		t.Fatal("record", c, v)
	}
	if c, v := call("POST", "/v1/activity/record", "alice", body); c != 200 || v["duplicates"] != float64(1) {
		t.Fatal("retry not idempotent", c, v)
	}
	if c, v := call("GET", "/v1/activity?workRef=github:pr:8iops/agent-gitops%231", "bob", ""); c != 200 || len(v["events"].([]any)) != 1 {
		t.Fatal("tenant colleague cannot read", c, v)
	}
	if c, v := call("GET", "/v1/activity", "mallory", ""); c != 200 || len(v["events"].([]any)) != 0 {
		t.Fatal("cross-tenant leak", c, v)
	}
	if admin := os.Getenv("EIGHTI_TEST_ADMIN_DATABASE_URL"); admin != "" {
		adb, e := sql.Open("pgx", admin)
		if e != nil {
			t.Fatal(e)
		}
		defer adb.Close()
		if _, e = adb.Exec(`INSERT INTO eighti.meta_instances VALUES('activity-fixture','fixture-instance','svc','activity-fixture','srv') ON CONFLICT DO NOTHING`); e != nil {
			t.Fatal(e)
		}
		if _, e = adb.Exec(`INSERT INTO eighti.meta_objects(tenant,instance_ref,kind,ref,subject,definition) VALUES('activity-fixture','fixture-instance','agent','centurion-fixture','alice','{}') ON CONFLICT DO NOTHING`); e != nil {
			t.Fatal(e)
		}
		_, v := call("GET", "/v1/activity", "bob", "")
		if ev := v["events"].([]any); len(ev) != 1 || ev[0].(map[string]any)["registeredAgentRef"] != "centurion-fixture" {
			t.Fatal("registered Agent not resolved from writer subject", v)
		}
	}
}
