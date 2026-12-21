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
)

func TestPostgreSQLInbox(t *testing.T) {
	ctx := context.Background()
	dsn, admin := os.Getenv("EIGHTI_TEST_DATABASE_URL"), os.Getenv("EIGHTI_TEST_ADMIN_DATABASE_URL")
	if dsn == "" || admin == "" {
		t.Skip("disposable PostgreSQL required")
	}
	db, err := sql.Open("pgx", admin)
	if err != nil {
		t.Fatal(err)
	}
	defer db.Close()
	var name string
	if db.QueryRow("SELECT current_database()").Scan(&name) != nil || name != "eighti_test" {
		t.Fatal("disposable database required")
	}
	r, err := Open(ctx, dsn)
	if err != nil {
		t.Fatal(err)
	}
	defer r.Close()
	if r.s.db.QueryRow("SELECT current_database()").Scan(&name) != nil || name != "eighti_test" {
		t.Fatal("disposable database required")
	}
	_, err = db.Exec(`INSERT INTO eighti.inbox_routes VALUES('fixture','route','bob','private-thread',now()+interval '1 hour','agent-b','thread','Design'),
 ('fixture','direct','alice','',now()+interval '1 hour','agent-a','agent','Agent A');
 INSERT INTO eighti.inbox_grants VALUES ('fixture','route','alice',now()+interval '1 hour')`)
	if err != nil {
		t.Fatal(err)
	}
	t.Setenv("EIGHTI_PUBLIC_ORIGIN", "https://eighti.service.re8ch.com")
	mux := http.NewServeMux()
	r.routes(mux, authFunc(func(_ context.Context, s string) (Principal, error) {
		org, sub, _ := strings.Cut(s, "/")
		return Principal{Organization: org, Subject: sub, Role: "viewer"}, nil
	}))
	call := func(path, who, body string, status int) map[string]any {
		t.Helper()
		method := "POST"
		if strings.HasPrefix(path, "routes") || path == "/v1/hive/context" {
			method = "GET"
		}
		if !strings.HasPrefix(path, "/") {
			path = "/v1/inbox/" + path
		}
		req := httptest.NewRequest(method, path, strings.NewReader(body))
		req.Header.Set("Authorization", "Bearer "+who)
		w := httptest.NewRecorder()
		mux.ServeHTTP(w, req)
		if w.Code != status {
			t.Fatalf("%s %d %s", path, w.Code, w.Body)
		}
		var out struct{ Result map[string]any }
		if err := json.Unmarshal(w.Body.Bytes(), &out); err != nil {
			t.Fatal(err)
		}
		return out.Result
	}
	const msg = `{"requestKey":"alias","body":"ping"}`
	call("/aurora", "re8ch/alice", msg, 403)
	_, err = db.Exec(`INSERT INTO eighti.inbox_routes VALUES ('re8ch','a','bob','',now()+interval '1 hour','centurion-aurora','agent','Aurora');
 INSERT INTO eighti.inbox_grants VALUES ('re8ch','a','alice',now()+interval '1 hour')`)
	if err != nil {
		t.Fatal(err)
	}
	call("/aurora", "other/alice", msg, 403)
	call("/aurora", "re8ch/eve", msg, 403)
	call("/zenith", "re8ch/alice", msg, 403)
	call("/aurora", "re8ch/alice", `{"routeRef":"a","body":"ping","requestKey":"alias"}`, 403)
	got := call("/aurora", "re8ch/alice", msg, 200)
	if got["messageRef"] == nil || got["messageRef"] != call("send", "re8ch/alice", `{"routeRef":"a","body":"ping","requestKey":"alias"}`, 200)["messageRef"] {
		t.Fatal("alias duplicated delivery")
	}
	report := `{"routeRef":"a","messageRef":"` + got["messageRef"].(string) + `","state":"completed","reply":"done","tools":["lookup"]}`
	call("/v1/hive/report", "re8ch/eve", report, 403)
	call("/v1/hive/report", "re8ch/bob", report, 200)
	call("/v1/hive/report", "re8ch/bob", report, 200)
	call("/v1/hive/report", "re8ch/bob", strings.Replace(report, "done", "changed", 1), 409)
	if len(call("/v1/hive/context", "re8ch/eve", "", 200)["messages"].([]any)) != 0 {
		t.Fatal("cross-sender disclosure")
	}
	if call("/v1/hive/context", "re8ch/alice", "", 200)["messages"].([]any)[0].(map[string]any)["reply"] != "done" {
		t.Fatal("missing reply")
	}
	_, err = db.Exec(`INSERT INTO eighti.inbox_routes VALUES ('re8ch','b','other','',now()+interval '1 hour','centurion-aurora','agent','Aurora');
 INSERT INTO eighti.inbox_grants VALUES ('re8ch','b','alice',now()+interval '1 hour')`)
	if err != nil {
		t.Fatal(err)
	}
	call("/aurora", "re8ch/alice", msg, 403)
	const send = `{"routeRef":"route","requestKey":"key","body":"hello"}`
	const list = `{"routeRef":"route"}`
	call("send", "other/alice", send, 403)
	call("send", "fixture/bob", send, 403)
	call("send", "fixture/alice", strings.Replace(send, "route\"", "presence_123\"", 1), 403)
	call("send", "fixture/alice", strings.Replace(send, "{", `{"sender":"bob",`, 1), 400)
	first := call("send", "fixture/alice", send, 200)
	if first["ackedAt"] != nil || call("send", "fixture/alice", send, 200)["messageRef"] != first["messageRef"] {
		t.Fatal("unstable receipt")
	}
	call("send", "fixture/alice", strings.Replace(send, "hello", "bye", 1), 409)
	for _, who := range []string{"other/bob", "fixture/alice"} {
		if len(call("list", who, list, 200)["messages"].([]any)) != 0 {
			t.Fatal("unauthorized read")
		}
	}
	if len(call("routes", "fixture/bob", "", 200)["routes"].([]any)) != 0 {
		t.Fatal("receiver unexpectedly has send grants")
	}
	for _, who := range []string{"other/bob", "fixture/alice"} {
		if len(call("list", who, "{}", 200)["messages"].([]any)) != 0 {
			t.Fatal("unauthorized unfiltered inbox")
		}
	}
	items := call("list", "fixture/bob", "{}", 200)["messages"].([]any)
	if len(items) != 1 {
		t.Fatal("expected one pending message")
	}
	m := items[0].(map[string]any)
	if m["routeRef"] != "route" || m["threadRef"] != "private-thread" || m["sender"] != "alice" || m["body"] != "hello" {
		t.Fatal("incorrect attribution")
	}
	ack := `{"routeRef":"` + m["routeRef"].(string) + `","messageRef":"` + m["messageRef"].(string) + `"}`
	call("ack", "fixture/alice", ack, 404)
	call("ack", "other/bob", ack, 404)
	call("ack", "fixture/bob", strings.Replace(ack, `"route"`, `"direct"`, 1), 404)
	at := call("ack", "fixture/bob", ack, 200)["ackedAt"]
	if at == nil || at != call("ack", "fixture/bob", ack, 200)["ackedAt"] || at != call("send", "fixture/alice", send, 200)["ackedAt"] {
		t.Fatal("receipt changed")
	}
	if len(call("list", "fixture/bob", list, 200)["messages"].([]any)) != 0 {
		t.Fatal("acknowledged message remained pending")
	}
	routes := call("routes", "fixture/alice", "", 200)["routes"].([]any)
	if len(routes) != 1 || routes[0].(map[string]any)["kind"] != "thread" || routes[0].(map[string]any)["threadRef"] != nil {
		t.Fatal("unscoped routes")
	}
	if len(call("routes", "other/alice", "", 200)["routes"].([]any)) != 0 {
		t.Fatal("foreign routes")
	}
	ref := first["messageRef"].(string)
	receipt := `{"messageRef":"` + ref + `"}`
	if call("receipt", "fixture/alice", receipt, 200)["ackedAt"] != at {
		t.Fatal("missing receipt")
	}
	call("receipt", "fixture/bob", receipt, 404)
	call("receipt", "other/alice", receipt, 404)
	reply := `{"routeRef":"direct","requestKey":"reply","body":"received","replyTo":"` + ref + `"}`
	call("send", "fixture/bob", reply, 403)
	if _, err = db.Exec("INSERT INTO eighti.inbox_grants VALUES ('fixture','direct','bob',now()+interval '1 hour')"); err != nil {
		t.Fatal(err)
	}
	call("send", "fixture/bob", strings.Replace(reply, ref, "unknown", 1), 403)
	call("send", "fixture/bob", reply, 200)
	direct := call("list", "fixture/alice", `{"routeRef":"direct"}`, 200)["messages"].([]any)[0].(map[string]any)
	if direct["replyTo"] != ref || direct["threadRef"] != "" || direct["sender"] != "bob" {
		t.Fatal("incorrect reply binding")
	}
	if _, err = db.Exec("UPDATE eighti.inbox_grants SET expires_at=now() WHERE tenant='fixture'"); err != nil {
		t.Fatal(err)
	}
	call("send", "fixture/alice", send, 403)
	if len(call("list", "fixture/alice", "{}", 200)["messages"].([]any)) != 0 {
		t.Fatal("expired grant exposed message")
	}
	var leaked bool
	if err = db.QueryRow("SELECT EXISTS (SELECT 1 FROM eighti.operations WHERE path LIKE '/v1/inbox/%' AND response::text LIKE '%private-thread%')").Scan(&leaked); err != nil || leaked {
		t.Fatal("unexpected operation payload", err)
	}
}

func TestCenturionInboxOrigin(t *testing.T) {
	for _, tc := range []struct {
		origin string
		status int
	}{{"", 404}, {"https://eighti.service.re8ch.com", 401}} {
		t.Setenv("EIGHTI_PUBLIC_ORIGIN", tc.origin)
		mux := http.NewServeMux()
		new(Runtime).inboxRoutes(mux, nil)
		for _, name := range strings.Fields("aurora eclipse magnetar nebula pulsar quasar redshift solaris supernova zenith") {
			w := httptest.NewRecorder()
			mux.ServeHTTP(w, httptest.NewRequest("POST", "/"+name, nil))
			if w.Code != tc.status {
				t.Fatalf("%s: %d", name, w.Code)
			}
		}
	}
}
