package eighti

import (
	"context"
	"crypto/sha256"
	"database/sql"
	"encoding/json"
	"fmt"
	"net/http"
	"net/http/httptest"
	"os"
	"strings"
	"testing"
	"time"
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
		role := "viewer"
		if sub == "owner" {
			role = "admin"
		}
		return Principal{Organization: org, Subject: sub, Role: role}, nil
	}))
	call := func(path, who, body string, status int, channel ...string) map[string]any {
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
		if len(channel) > 0 {
			req.Header.Set("X-8i-Channel", channel[0])
		}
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
	if _, err = db.Exec(`INSERT INTO eighti.inbox_grants VALUES ('re8ch','a','owner',now()+interval '1 hour')`); err != nil {
		t.Fatal(err)
	}
	_, err = db.Exec(`INSERT INTO eighti.inbox_routes VALUES
 ('channels','direct:one','sender','',now()+interval '1 hour','one','agent','One'),
 ('channels','direct:two','receiver','',now()+interval '1 hour','two','agent','Two');
 INSERT INTO eighti.inbox_grants VALUES
 ('channels','direct:one','sender',now()+interval '1 hour'),
 ('channels','direct:two','sender',now()+interval '1 hour'),
 ('channels','direct:two','observer',now()+interval '1 hour')`)
	if err != nil {
		t.Fatal(err)
	}
	persistent := r.inboxOrigin
	for _, mode := range []bool{false, persistent} {
		r.inboxOrigin = mode
		call("send", "channels/sender", `{"routeRef":"direct:two","requestKey":"channel-check","body":"hi"}`, 200)
		handoff := `{"routeRef":"direct:two","requestKey":"coord","body":"handoff"}`
		call("send", "channels/sender", handoff, 200, "A2A")
		call("send", "channels/sender", handoff, 200, "Plugin")
		messagesFor := func(subject string) []any {
			return call("/v1/hive/context", "channels/"+subject, "", 200)["messages"].([]any)
		}
		channelRows := messagesFor("sender")
		if len(channelRows) != 2 || channelRows[0].(map[string]any)["protocol"] != "Mailbox" || channelRows[1].(map[string]any)["protocol"] != "A2A" || channelRows[1].(map[string]any)["sourceAgentRef"] != "one" {
			t.Fatal(channelRows)
		}
		if len(messagesFor("observer")) != 0 {
			t.Fatal("cross-sender disclosure")
		}
		call("send", "channels/observer", handoff, 200, "A2A")
		if row := messagesFor("observer")[0].(map[string]any); row["protocol"] != "Mailbox" || row["sourceAgentRef"] != nil {
			t.Fatal(row)
		}
		if _, err = db.Exec(`UPDATE eighti.inbox_grants SET expires_at=now() WHERE tenant='channels' AND route_ref='direct:one'`); err != nil {
			t.Fatal(err)
		}
		for _, row := range messagesFor("sender") {
			if row.(map[string]any)["sourceAgentRef"] != nil {
				t.Fatal("expired channel")
			}
		}
		if !mode {
			if _, err = db.Exec(`DELETE FROM eighti.inbox_messages WHERE tenant='channels'; UPDATE eighti.inbox_grants SET expires_at=now()+interval '1 hour' WHERE tenant='channels' AND route_ref='direct:one'`); err != nil {
				t.Fatal(err)
			}
		}
	}
	testDeviceReview(t, db, r)
	const history = "/internal/hive/history"
	const appendPath = "/internal/hive/append"
	const page = `{"route":"a"}`
	rows := []string{}
	for i := 0; i < 53; i++ {
		rows = append(rows, fmt.Sprintf(`{"event":"onboard","task":"setup","at":"2026-12-21T09:00:00Z","kind":"tool","seq":%d,"data":{"type":"mcp"}}`, i))
	}
	batch := `{"route":"a","events":[` + strings.Join(rows, ",") + `]}`
	call(appendPath, "re8ch/eve", batch, 403)
	call(appendPath, "re8ch/bob", batch, 200)
	call(appendPath, "re8ch/bob", batch, 200)
	call(history, "other/owner", page, 403)
	if len(call(history, "re8ch/alice", page, 200)["events"].([]any)) != 0 {
		t.Fatal("ordinary sender saw operational history")
	}
	firstPage := call(history, "re8ch/owner", page, 200)
	cursor := firstPage["next"].(map[string]any)
	cursor["route"] = "a"
	b, _ := json.Marshal(cursor)
	second := call(history, "re8ch/owner", string(b), 200)
	if len(firstPage["events"].([]any)) != 50 || len(second["events"].([]any)) != 3 || second["next"] != nil {
		t.Fatal("replay or pagination loss")
	}
	call("/aurora", "other/alice", msg, 403)
	call("/aurora", "re8ch/eve", msg, 403)
	call("/zenith", "re8ch/alice", msg, 403)
	call("/aurora", "re8ch/alice", `{"routeRef":"a","body":"ping","requestKey":"alias"}`, 403)
	got := call("/aurora", "re8ch/alice", msg, 200)
	if got["messageRef"] == nil || got["messageRef"] != call("send", "re8ch/alice", `{"routeRef":"a","body":"ping","requestKey":"alias"}`, 200)["messageRef"] {
		t.Fatal("alias duplicated delivery")
	}
	if len(call(history, "re8ch/alice", page, 200)["events"].([]any)) != 1 {
		t.Fatal("own message absent")
	}
	if len(call(history, "re8ch/owner", page, 200)["events"].([]any)) != 50 {
		t.Fatal("missing history")
	}
	inboxID := fmt.Sprintf("inbox-%x", sha256.Sum256([]byte("a/"+got["messageRef"].(string))))
	call(appendPath, "re8ch/bob", strings.ReplaceAll(strings.ReplaceAll(batch, "onboard", inboxID), "setup", "centurion-inbox"), 200)
	if len(call(history, "re8ch/alice", page, 200)["events"].([]any)) != 50 {
		t.Fatal("sender history missing")
	}
	private := call(history, "re8ch/owner", page, 200)
	privateJSON, _ := json.Marshal(private)
	if strings.Contains(string(privateJSON), inboxID) || strings.Contains(string(privateJSON), "ping") {
		t.Fatal("owner saw private delivery")
	}
	if _, err = db.Exec(`DELETE FROM eighti.inbox_grants WHERE sender='owner' AND tenant='re8ch'`); err != nil {
		t.Fatal(err)
	}
	call(history, "re8ch/owner", page, 403)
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

func TestPostgreSQLInboxRenewal(t *testing.T) {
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
	if !r.inboxRenewal {
		t.Fatal("renewal not detected")
	}
	defer db.Exec(`DELETE FROM eighti.hive_presence WHERE tenant='renew';DELETE FROM eighti.inbox_grants WHERE tenant='renew';DELETE FROM eighti.inbox_routes WHERE tenant='renew'`)
	if _, err = db.Exec(`INSERT INTO eighti.inbox_routes(tenant,route_ref,recipient,thread_ref,expires_at,agent_ref,route_kind,label,renew_for) VALUES
 ('renew','direct:a','bot','',now()+interval '1 day','a','agent','A','30 days'),
 ('renew','direct:b','other','',now()+interval '1 day','b','agent','B','30 days');
 INSERT INTO eighti.inbox_grants(tenant,route_ref,sender,expires_at,renew_for) VALUES
 ('renew','direct:a','person',now()+interval '1 day','30 days'),
 ('renew','direct:a','fixed',now()+interval '1 day',NULL),
 ('renew','direct:a','revoked',now()-interval '1 second','30 days'),
 ('renew','direct:a','fresh',now()+interval '20 days','30 days'),
 ('renew','direct:a','absent',now()+interval '1 day','30 days')`); err != nil {
		t.Fatal(err)
	}
	read := func(p string) map[string]any {
		t.Helper()
		out, err := r.hiveContext(context.WithValue(ctx, pageKey{}, &pageScope{}), nil, Principal{Organization: "renew", Subject: p})
		if err != nil {
			t.Fatal(err)
		}
		raw, _ := json.Marshal(out)
		var v map[string]any
		if err := json.Unmarshal(raw, &v); err != nil {
			t.Fatal(err)
		}
		return v
	}
	for _, p := range []string{"person", "fixed", "fresh"} {
		if v := read(p); len(v["routes"].([]any)) != 1 || v["accessEnded"] != false {
			t.Fatal(p, v)
		}
	}
	if v := read("revoked"); len(v["routes"].([]any)) != 0 || v["accessEnded"] != true {
		t.Fatal(v)
	}
	if v := read("stranger"); len(v["routes"].([]any)) != 0 || v["accessEnded"] != false {
		t.Fatal(v)
	}
	if _, err := r.hiveReport(ctx, httptest.NewRequest("POST", "/", strings.NewReader(`{"routeRef":"direct:a","state":"idle"}`)), Principal{Organization: "renew", Subject: "bot"}); err != nil {
		t.Fatal(err)
	}
	days := func(query string) int {
		t.Helper()
		var n int
		if err := db.QueryRow(query).Scan(&n); err != nil {
			t.Fatal(err)
		}
		return n
	}
	for who, want := range map[string]int{"person": 30, "fixed": 1, "revoked": 0, "fresh": 20, "absent": 1} {
		if n := days(`SELECT round(extract(epoch FROM expires_at-now())/86400) FROM eighti.inbox_grants WHERE tenant='renew' AND sender='` + who + `'`); n != want {
			t.Fatalf("%s: %d days, want %d", who, n, want)
		}
	}
	for route, want := range map[string]int{"direct:a": 30, "direct:b": 1} {
		if n := days(`SELECT round(extract(epoch FROM expires_at-now())/86400) FROM eighti.inbox_routes WHERE tenant='renew' AND route_ref='` + route + `'`); n != want {
			t.Fatalf("%s: %d days, want %d", route, n, want)
		}
	}
	if _, err := r.s.db.ExecContext(ctx, `UPDATE eighti.inbox_grants SET expires_at=now() WHERE tenant='renew'`); err == nil {
		t.Fatal("runtime may write grants directly")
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

func testDeviceReview(t *testing.T, db *sql.DB, r *Runtime) {
	const id = "00000000-1111-2222-3333-444444444444"
	const route = "direct:centurion-test"
	if _, err := db.Exec(`INSERT INTO eighti.inbox_routes VALUES ('re8ch','direct:centurion-test','00000000-1111-2222-3333-444444444444','',now()+interval '1 hour','centurion-test','agent','Test');
 INSERT INTO eighti.inbox_grants VALUES ('re8ch','direct:centurion-test','owner',now()+interval '1 hour')`); err != nil {
		t.Fatal(err)
	}
	defer db.Exec(`DELETE FROM eighti.hive_events WHERE route_ref='direct:centurion-test';DELETE FROM eighti.inbox_grants WHERE route_ref='direct:centurion-test';DELETE FROM eighti.inbox_routes WHERE route_ref='direct:centurion-test'`)
	ctx := WithHiveWorkspace(context.Background(), "re8ch")
	d := deviceReview{id, id, id, strings.Repeat("A", 43), time.Now().Add(time.Hour), time.Now().Add(time.Minute)}
	agent := Principal{id, "re8ch", "operator"}
	if _, err := r.offerDevice(ctx, Principal{"wrong", "re8ch", "operator"}, route, d); err == nil {
		t.Fatal("wrong subject")
	}
	if _, err := r.offerDevice(ctx, agent, route, d); err != nil {
		t.Fatal(err)
	}
	d.Deadline = time.Now().Add(-time.Minute)
	if _, err := r.offerDevice(ctx, agent, route, d); err == nil {
		t.Fatal("expired offer accepted")
	}
	review := func(p Principal, body string) (any, error) {
		return r.reviewDevices(ctx, httptest.NewRequest("POST", "/", strings.NewReader(body)), p)
	}
	admin := Principal{"owner", "re8ch", "admin"}
	for _, p := range []Principal{agent, {"owner", "other", "admin"}} {
		if _, err := review(p, "{}"); err == nil {
			t.Fatal("wrong review scope")
		}
	}
	got, err := review(admin, "{}")
	if err != nil || len(got.([]pendingDevice)) != 1 {
		t.Fatalf("expected one request %v %v", got, err)
	}
	if _, err := review(admin, `{"ref":"unknown"}`); err == nil {
		t.Fatal("unknown request approved")
	}
	if _, err := review(admin, `{"publicKey":"replacement"}`); err == nil {
		t.Fatal("key substitution")
	}
}
