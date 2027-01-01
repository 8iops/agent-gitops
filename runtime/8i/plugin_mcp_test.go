package eighti

import (
	"context"
	"crypto/sha256"
	"database/sql"
	"encoding/json"
	"errors"
	"fmt"
	"io"
	"net/http"
	"net/http/httptest"
	"os"
	"strings"
	"testing"
	"time"

	"github.com/modelcontextprotocol/go-sdk/mcp"
)

const pluginTestOrigin = "https://eighti.example"

func pluginRuntime(t *testing.T, r *Runtime) *Runtime {
	t.Helper()
	if err := r.EnablePlugin(pluginTestOrigin, "https://identity.example/auth/v1"); err != nil {
		t.Fatal(err)
	}
	return r
}

func TestPluginSignIn(t *testing.T) {
	for _, bad := range [][2]string{{"http://eighti.example", "https://identity.example"}, {"https://eighti.example/x", "https://identity.example"}, {"https://eighti.example", "http://identity.example"}, {"", ""}} {
		if (&Runtime{}).EnablePlugin(bad[0], bad[1]) == nil {
			t.Fatal("accepted", bad)
		}
	}
	auth := authFunc(func(_ context.Context, s string) (Principal, error) {
		switch s {
		case "good":
			return Principal{Organization: "one", Subject: "alice", Role: "viewer"}, nil
		case "outage":
			return Principal{}, errAuthority
		}
		return Principal{}, errors.New("invalid identity")
	})
	h := pluginRuntime(t, &Runtime{}).Handler(auth)
	try := func(method, path, bearer string) *httptest.ResponseRecorder {
		req := httptest.NewRequest(method, pluginTestOrigin+path, strings.NewReader(`{"jsonrpc":"2.0","id":1,"method":"tools/list"}`))
		req.Header.Set("Content-Type", "application/json")
		req.Header.Set("Accept", "application/json, text/event-stream")
		if bearer != "" {
			req.Header.Set("Authorization", "Bearer "+bearer)
		}
		w := httptest.NewRecorder()
		h.ServeHTTP(w, req)
		return w
	}
	const metadata = pluginTestOrigin + "/.well-known/oauth-protected-resource/plugin/mcp"
	for _, method := range []string{"POST", "GET"} {
		for _, bearer := range []string{"", "expired"} {
			w := try(method, "/plugin/mcp", bearer)
			if w.Code != 401 || w.Header().Get("WWW-Authenticate") != `Bearer resource_metadata="`+metadata+`"` {
				t.Fatal(method, bearer, w.Code, w.Header())
			}
		}
	}
	if w := try("POST", "/plugin/mcp", "outage"); w.Code != 503 || w.Header().Get("WWW-Authenticate") != "" {
		t.Fatal("an outage asked for a new sign-in", w.Code)
	}
	var doc struct {
		Resource string   `json:"resource"`
		Servers  []string `json:"authorization_servers"`
	}
	w := try("GET", strings.TrimPrefix(metadata, pluginTestOrigin), "")
	if json.Unmarshal(w.Body.Bytes(), &doc) != nil || doc.Resource != pluginTestOrigin+"/plugin/mcp" || len(doc.Servers) != 1 || doc.Servers[0] != "https://identity.example/auth/v1" {
		t.Fatal(w.Code, w.Body)
	}
	// No session is needed: a client that was idle for hours just calls again.
	if w = try("POST", "/plugin/mcp", "good"); w.Code != 200 || !strings.Contains(w.Body.String(), "send_task") {
		t.Fatal(w.Code, w.Body)
	}
	off := httptest.NewRecorder()
	(&Runtime{}).Handler(auth).ServeHTTP(off, httptest.NewRequest("POST", "/plugin/mcp", nil))
	if off.Code != 404 {
		t.Fatal("endpoint exists without configuration", off.Code)
	}
}

type roundTrip func(*http.Request) (*http.Response, error)

func (f roundTrip) RoundTrip(r *http.Request) (*http.Response, error) { return f(r) }

// A workspace choice reaches Identity's membership answer, and never marks a Hive page.
func TestConnectorWorkspace(t *testing.T) {
	ctx, scope := withConnectorWorkspace(context.Background(), "one")
	if scope.requested != "one" || ctx.Value(pageKey{}) != nil {
		t.Fatal("a connector request looks like a Hive page")
	}
	nodes := nodeOwner(func(context.Context, *http.Request, Principal) (any, error) { return nil, nil })
	if _, err := nodes(ctx, nil, Principal{}); err == nil || err.Error() != "hive_session_required" {
		t.Fatal("a connector reached a local node", err)
	}
	r := &Runtime{}
	if _, err := r.reviewDevices(ctx, nil, Principal{Organization: "re8ch", Role: "admin"}); err == nil || err.Error() != "device_review_denied" {
		t.Fatal("a connector reached device approval", err)
	}
}

func TestPostgreSQLPlugin(t *testing.T) {
	dsn, admin := os.Getenv("EIGHTI_TEST_DATABASE_URL"), os.Getenv("EIGHTI_TEST_ADMIN_DATABASE_URL")
	if dsn == "" || admin == "" {
		t.Skip("disposable PostgreSQL required")
	}
	ctx := context.Background()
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
	if _, err = db.Exec(`INSERT INTO eighti.inbox_routes VALUES
 ('plugin','direct:centurion-aurora','aurora','',now()+interval '1 hour','centurion-aurora','agent','Aurora'),
 ('plugin','direct:centurion-nebula','nebula','',now()+interval '1 hour','centurion-nebula','agent','Nebula');
 INSERT INTO eighti.inbox_grants VALUES ('plugin','direct:centurion-aurora','alice',now()+interval '1 hour'),('plugin','direct:centurion-nebula','bob',now()+interval '1 hour')`); err != nil {
		t.Fatal(err)
	}
	defer func(d time.Duration) { pluginPoll = d }(pluginPoll)
	pluginPoll = 100 * time.Millisecond
	// The bearer is "organization/subject"; membership is that organization only.
	auth := authFunc(func(ctx context.Context, s string) (Principal, error) {
		org, sub, _ := strings.Cut(s, "/")
		scope, _ := ctx.Value(connectorKey{}).(*pageScope)
		if scope != nil {
			if scope.requested != "" && scope.requested != org {
				return Principal{}, errors.New("organization unavailable")
			}
			scope.organizations = []workspace{{org, "Label"}}
		}
		role := "viewer"
		if sub == "op" {
			role = "operator"
		}
		return Principal{Organization: org, Subject: sub, Role: role}, nil
	})
	handler := pluginRuntime(t, r).Handler(auth)
	server := httptest.NewServer(handler)
	defer server.Close()
	connect := func(who string) *mcp.ClientSession {
		t.Helper()
		client := &http.Client{Transport: roundTrip(func(req *http.Request) (*http.Response, error) {
			req = req.Clone(req.Context())
			req.Header.Set("Authorization", "Bearer "+who)
			return http.DefaultTransport.RoundTrip(req)
		})}
		s, err := mcp.NewClient(&mcp.Implementation{Name: "test", Version: "1"}, nil).Connect(ctx, &mcp.StreamableClientTransport{Endpoint: server.URL + "/plugin/mcp", HTTPClient: client, DisableStandaloneSSE: true}, nil)
		if err != nil {
			t.Fatal(err)
		}
		t.Cleanup(func() { s.Close() })
		return s
	}
	type M = map[string]any
	call := func(s *mcp.ClientSession, tool string, in M, wantErr string) M {
		t.Helper()
		res, err := s.CallTool(ctx, &mcp.CallToolParams{Name: tool, Arguments: in})
		if err != nil {
			t.Fatal(tool, err)
		}
		text := res.Content[0].(*mcp.TextContent).Text
		if (wantErr != "") != res.IsError || !strings.Contains(text, wantErr) {
			t.Fatalf("%s: want error %q, got %s", tool, wantErr, text)
		}
		var out M
		if wantErr == "" && json.Unmarshal([]byte(text), &out) != nil {
			t.Fatal(tool, text)
		}
		return out
	}
	alice, bob, stranger := connect("plugin/alice"), connect("plugin/bob"), connect("elsewhere/alice")

	tools, err := alice.ListTools(ctx, nil)
	if err != nil || len(tools.Tools) != 15 {
		t.Fatal(len(tools.Tools), err)
	}
	for _, v := range tools.Tools {
		writes := v.Name == "send_task" || v.Name == "grade_task" || v.Name == "call_catalog_tool" || v.Name == "submit_workflow"
		if v.Annotations == nil || v.Annotations.ReadOnlyHint == writes || v.Title == "" {
			t.Fatal("wrong hints for", v.Name)
		}
		raw, _ := json.Marshal(v.InputSchema)
		if !strings.Contains(string(raw), `"workspace"`) || strings.Contains(string(raw), "inWorkspace") {
			t.Fatal(v.Name, string(raw))
		}
	}

	list := call(alice, "list_centurions", M{}, "")
	agents := list["centurions"].([]any)
	if len(agents) != 1 || agents[0].(M)["centurion"] != "centurion-aurora" || agents[0].(M)["available"] != false || list["workspaces"].([]any)[0].(M)["ref"] != "plugin" {
		t.Fatal(list)
	}
	call(alice, "list_centurions", M{"workspace": "elsewhere"}, "not a member")
	call(alice, "list_centurions", M{"workspace": "../x"}, "invalid workspace")
	if got := call(stranger, "list_centurions", M{}, "")["centurions"].([]any); len(got) != 0 {
		t.Fatal("another organization's agents", got)
	}

	// Name, short name and reference all reach the same agent. A retry sends once.
	call(alice, "send_task", M{"centurion": "Nebula", "message": "x"}, "no agent named")
	call(alice, "send_task", M{"centurion": "Aurora", "message": " "}, "invalid_message")
	first := call(alice, "send_task", M{"centurion": "aurora", "message": "Fix the flaky test", "requestKey": "k1"}, "")
	if again := call(alice, "send_task", M{"centurion": "centurion-aurora", "message": "Fix the flaky test", "requestKey": "k1"}, ""); again["taskRef"] != first["taskRef"] {
		t.Fatal("a retry created a second task")
	}
	call(alice, "send_task", M{"centurion": "Aurora", "message": "Other", "requestKey": "k1"}, "request_key_reused")
	ref := first["taskRef"].(string)
	snapshot, err := r.hiveContext(ctx, nil, Principal{Organization: "plugin", Subject: "alice"})
	var observed struct {
		Messages []struct{ Protocol, MessageRef string }
	}
	if err != nil || json.Unmarshal(snapshot.(json.RawMessage), &observed) != nil || len(observed.Messages) != 1 || observed.Messages[0].MessageRef != ref || observed.Messages[0].Protocol != "Plugin" {
		t.Fatal("missing plugin origin", err)
	}
	if got := call(alice, "get_task", M{"taskRef": ref, "waitSeconds": 1}, ""); got["state"] != "queued" || got["centurion"] != "centurion-aurora" {
		t.Fatal(got)
	}
	call(alice, "get_task", M{"taskRef": ref, "waitSeconds": 21}, "0 to 20")
	call(bob, "get_task", M{"taskRef": ref}, "not among")
	call(stranger, "get_task", M{"taskRef": ref}, "not among")
	call(bob, "read_history", M{"centurion": "Aurora"}, "no agent named")

	// The Centurion reports through its own route while the client waits.
	go func() {
		time.Sleep(400 * time.Millisecond)
		body := `{"routeRef":"direct:centurion-aurora","messageRef":"` + ref + `","state":"completed","reply":"Done in https://github.com/8iops/x/pull/7, again https://github.com/8iops/x/pull/7","tools":["shell"]}`
		req, _ := http.NewRequest("POST", server.URL+"/v1/hive/report", strings.NewReader(body))
		req.Header.Set("Authorization", "Bearer plugin/aurora")
		if res, err := http.DefaultClient.Do(req); err != nil || res.StatusCode != 200 {
			t.Error("report", res, err)
		}
	}()
	done := call(alice, "get_task", M{"taskRef": ref, "waitSeconds": 10}, "")
	if links, _ := done["links"].([]any); done["state"] != "completed" || len(links) != 1 || links[0] != "https://github.com/8iops/x/pull/7" {
		t.Fatal(done)
	}
	list = call(alice, "list_centurions", M{}, "")
	if a := list["centurions"].([]any)[0].(M); a["available"] != true || a["unfinishedTasks"] != 0.0 {
		t.Fatal(a)
	}
	// The Centurion reports its own usage, and only its own.
	if got := call(alice, "list_capacity", M{}, ""); len(got["accounts"].([]any)) != 0 || len(got["agentsWithoutUsage"].([]any)) != 1 {
		t.Fatal(got)
	}
	usage := func(who, pool string, status int) {
		t.Helper()
		body := fmt.Sprintf(`{"routeRef":"direct:centurion-aurora","usage":{"service":"chatgpt","plan":"business","pool":"%s","windows":[{"minutes":10080,"usedPercent":2,"resetsAt":%d}],"readAt":%d}}`,
			pool, time.Now().Add(100*time.Hour).Unix(), time.Now().Unix())
		req, _ := http.NewRequest("POST", server.URL+"/v1/hive/usage", strings.NewReader(body))
		req.Header.Set("Authorization", "Bearer "+who)
		if res, err := http.DefaultClient.Do(req); err != nil || res.StatusCode != status {
			t.Fatal("usage", who, res, err)
		}
	}
	usage("plugin/alice", "0123456789abcdef", 403)
	usage("plugin/aurora", "someone@example.com", 400)
	usage("plugin/aurora", "0123456789abcdef", 200)
	account := call(alice, "list_capacity", M{}, "")["accounts"].([]any)[0].(M)
	if account["pace"] != "go" || account["leftPercent"] != 98.0 || account["agents"].([]any)[0].(M)["agent"] != "centurion-aurora" {
		t.Fatal(account)
	}
	if got := call(stranger, "list_capacity", M{}, ""); len(got["accounts"].([]any)) != 0 {
		t.Fatal("another organization's usage", got)
	}
	second := call(alice, "send_task", M{"centurion": "Aurora", "message": strings.Repeat("长", 400)}, "")
	tasks := call(alice, "list_tasks", M{"centurion": "Aurora", "limit": 1}, "")["tasks"].([]any)
	if len(tasks) != 1 || tasks[0].(M)["taskRef"] != second["taskRef"] || len([]rune(tasks[0].(M)["message"].(string))) != 301 {
		t.Fatal(tasks)
	}
	if events := call(alice, "read_history", M{"centurion": "Aurora"}, "")["events"].([]any); len(events) != 2 {
		t.Fatal(events)
	}
	// Only the sender grades a finished work order. The agent cannot write a grade.
	call(alice, "grade_task", M{"taskRef": ref, "passed": 1, "failed": 0}, "no finished work order")
	order := call(alice, "send_task", M{"centurion": "Aurora", "message": "WORK ORDER v1\nFix it."}, "")["taskRef"].(string)
	grade := M{"taskRef": order, "passed": 9, "failed": 1}
	call(alice, "grade_task", grade, "no finished work order")
	asAgent := func(path, body string) int {
		req, _ := http.NewRequest("POST", server.URL+path, strings.NewReader(body))
		req.Header.Set("Authorization", "Bearer plugin/aurora")
		res, err := http.DefaultClient.Do(req)
		if err != nil {
			t.Fatal(err)
		}
		res.Body.Close()
		return res.StatusCode
	}
	if code := asAgent("/v1/hive/report", `{"routeRef":"direct:centurion-aurora","messageRef":"`+order+`","state":"completed","reply":"RESULT: READY"}`); code != 200 {
		t.Fatal(code)
	}
	call(bob, "grade_task", grade, "no finished work order")
	call(alice, "grade_task", M{"taskRef": order, "passed": 0, "failed": 0}, "invalid_grade")
	entry := `{"route":"direct:centurion-aurora","events":[{"event":"e","task":"centurion-work","at":"2026-12-21T09:00:00Z","kind":"%s","data":{%s}}]}`
	if code := asAgent("/v1/hive/grade", `{"messageRef":"`+order+`","passed":10,"failed":0}`); code != 404 {
		t.Fatal("agent graded itself", code)
	}
	if code := asAgent("/internal/hive/append", fmt.Sprintf(entry, "grade", `"text":"10/10"`)); code != 400 {
		t.Fatal("agent appended a grade", code)
	}
	if code := asAgent("/internal/hive/append", fmt.Sprintf(entry, "checkpoint", `"image_digest":"sha256:a","served_models":"openai/m:2"`)); code != 200 {
		t.Fatal(code)
	}
	call(alice, "grade_task", grade, "")
	newest := call(alice, "read_history", M{"centurion": "Aurora"}, "")["events"].([]any)[0].(M)
	sent := fmt.Sprintf("inbox-%x", sha256.Sum256([]byte("direct:centurion-aurora/"+order)))
	if data := newest["data"].(M); newest["kind"] != "grade" || newest["event"] != sent || data["passed"] != 9.0 || data["total"] != 10.0 {
		t.Fatal(newest)
	}
	if got := call(alice, "list_activity", M{"limit": 5}, ""); got["organizationRef"] != "plugin" {
		t.Fatal(got)
	}
	call(alice, "list_agents", M{}, "")
	call(alice, "list_catalog", M{}, "")
	call(alice, "search_workflows", M{"query": "deploy"}, "")
	call(alice, "submit_workflow", M{"name": "x", "description": "y", "workflow": "z"}, "operator role")
	call(alice, "call_catalog_tool", M{"serverRef": "a", "revisionRef": "b", "toolName": "c"}, "list_catalog again")
	call(alice, "load_workflow", M{"skillRef": "none", "instruction": "x"}, "workflow_unavailable")
	call(connect("plugin/op"), "submit_workflow", M{"name": "plugin-draft", "description": "Checks a release", "workflow": "Read the release notes."}, "")
	// The audit record belongs to the caller and can be read back.
	var op string
	if err = db.QueryRow(`SELECT operation_id FROM eighti.operations WHERE tenant='plugin' AND subject='alice' AND path='/v1/inbox/send' AND state='Completed' LIMIT 1`).Scan(&op); err != nil {
		t.Fatal(err)
	}
	if got := call(alice, "get_operation", M{"operationId": op}, ""); got["state"] != "Completed" {
		t.Fatal(got)
	}
	call(bob, "get_operation", M{"operationId": op}, "operation_unavailable")

	req, _ := http.NewRequest("GET", server.URL+"/internal/hive/nodes", nil)
	req.Header.Set("Authorization", "Bearer plugin/alice")
	if res, err := http.DefaultClient.Do(req); err != nil || res.StatusCode != 404 && res.StatusCode != 403 {
		b, _ := io.ReadAll(res.Body)
		t.Fatal(res.StatusCode, string(b))
	}
}
