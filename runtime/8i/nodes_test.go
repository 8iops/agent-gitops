package eighti

import (
	"context"
	"database/sql"
	"encoding/json"
	"fmt"
	"net/http"
	"net/http/httptest"
	"os"
	"strings"
	"sync"
	"sync/atomic"
	"testing"
	"time"
)

func TestNodeRoutesAreOptIn(t *testing.T) {
	mux := http.NewServeMux()
	(&Runtime{}).nodeRoutes(mux, nil)
	w := httptest.NewRecorder()
	mux.ServeHTTP(w, httptest.NewRequest("POST", "/v1/node/sync", strings.NewReader("{}")))
	if w.Code != 404 {
		t.Fatal(w.Code)
	}
}

func TestPostgreSQLNodes(t *testing.T) {
	dsn, admin := os.Getenv("EIGHTI_TEST_DATABASE_URL"), os.Getenv("EIGHTI_TEST_ADMIN_DATABASE_URL")
	if dsn == "" || admin == "" {
		t.Skip("disposable PostgreSQL required")
	}
	db, err := sql.Open("pgx", admin)
	if err != nil {
		t.Fatal(err)
	}
	defer db.Close()
	r, err := Open(context.Background(), dsn)
	if err != nil {
		t.Fatal(err)
	}
	defer r.Close()
	var name string
	if r.s.db.QueryRow("SELECT current_database()").Scan(&name) != nil || name != "eighti_test" {
		t.Fatal("disposable database required")
	}
	identity := &fakeIdentity{nodes: map[string]*fakeNode{}}
	authority := httptest.NewServer(identity)
	defer authority.Close()
	if err = r.EnableNodes(NodeAuthority{Endpoint: authority.URL, RPC: authority.URL}); err != nil {
		t.Fatal(err)
	}
	if (&Runtime{}).EnableNodes(NodeAuthority{Endpoint: "http://identity.example", RPC: authority.URL}) == nil {
		t.Fatal("clear text authority accepted")
	}
	defer func(d time.Duration) { nodeWait = d }(nodeWait)
	nodeWait = 3 * time.Second
	mux := http.NewServeMux()
	r.routes(mux, authFunc(func(_ context.Context, s string) (Principal, error) {
		org, sub, _ := strings.Cut(s, "/")
		return Principal{Organization: org, Subject: sub, Role: "admin"}, nil
	}))
	call := func(path, who string, body any, page bool, status int) map[string]any {
		t.Helper()
		raw, _ := json.Marshal(body)
		method := "POST"
		if body == nil {
			method = "GET"
		}
		ctx := context.Background()
		if page {
			ctx = WithHiveWorkspace(ctx, "")
		}
		req := httptest.NewRequest(method, path, strings.NewReader(string(raw))).WithContext(ctx)
		if who != "" {
			req.Header.Set("Authorization", "Bearer "+who)
		}
		w := httptest.NewRecorder()
		mux.ServeHTTP(w, req)
		if w.Code != status {
			t.Fatalf("%s as %q: %d %s", path, who, w.Code, w.Body)
		}
		var out struct{ Result map[string]any }
		json.Unmarshal(w.Body.Bytes(), &out)
		return out.Result
	}
	type M = map[string]any
	const hive = "/internal/hive/"
	const neo, other = "aaaaaaaa-0000-4000-8000-000000000001", "aaaaaaaa-0000-4000-8000-000000000002"
	const owner, admin2 = "nodes/" + neo, "nodes/" + other
	pair := func() (string, string) {
		t.Helper()
		ref, code, token := identity.request("Neo's Mac")
		call("/v1/node/sync", token, M{}, false, 401)
		// An API bearer without a Hive page can neither approve nor dispatch.
		call(hive+"node-pair", owner, M{"code": code, "approve": true}, false, 403)
		shown := code[:4] + "-" + strings.ToLower(code[4:])
		if call(hive+"node-pair", owner, M{"code": shown, "approve": false}, true, 200)["name"] != "Neo's Mac" {
			t.Fatal("wrong pairing preview")
		}
		call("/v1/node/sync", token, M{}, false, 401)
		if got := call(hive+"node-pair", owner, M{"code": shown, "approve": true}, true, 200)["nodeRef"]; got != ref {
			t.Fatal("approved another node")
		}
		call(hive+"node-pair", admin2, M{"code": code, "approve": true}, true, 404)
		return ref, token
	}
	node, token := pair()
	call(hive+"node-pair", owner, M{"code": "AEIOUAEI", "approve": true}, true, 400)

	// The node credential opens no organization route, and a user bearer is not a node.
	call("/v1/node/sync", owner, M{}, false, 401)
	call("/v1/node/sync", "8in_wrong", M{}, false, 401)
	call("/v1/node/sync", "8in_"+strings.Repeat("w", 43), M{}, false, 401)

	agents := []M{{"id": "claude", "version": "2.1.0 (Claude Code)"}}
	poll := func(tok string, active []string, wait bool, status int) M {
		t.Helper()
		return call("/v1/node/sync", tok, M{"agents": agents, "active": active, "wait": wait}, false, status)
	}
	poll(token, nil, false, 200)
	task := M{"nodeRef": node, "agent": "claude", "requestKey": "k1", "body": "run the tests"}
	agents[0]["running"] = true
	agents[0]["signedIn"] = false
	inventory := poll(token, nil, false, 200)["reportedAgents"].([]any)[0].(M)
	if inventory["running"] != true || inventory["signedIn"] != false {
		t.Fatal(inventory)
	}
	call(hive+"node-send", owner, task, true, 409)
	agents[0]["signedIn"] = true
	poll(token, nil, false, 200)
	call(hive+"node-send", owner, task, false, 403)
	call(hive+"node-send", admin2, task, true, 403)
	call(hive+"node-send", "elsewhere/"+neo, task, true, 403)
	call(hive+"node-send", owner, M{"nodeRef": node, "agent": "codex", "requestKey": "k0", "body": "x"}, true, 409)
	if len(call(hive+"nodes", admin2, nil, true, 200)["nodes"].([]any)) != 0 {
		t.Fatal("another administrator saw a personal computer")
	}

	// The long poll answers as soon as the owner dispatches.
	go func() {
		time.Sleep(200 * time.Millisecond)
		raw, _ := json.Marshal(task)
		req := httptest.NewRequest("POST", hive+"node-send", strings.NewReader(string(raw))).WithContext(WithHiveWorkspace(context.Background(), ""))
		req.Header.Set("Authorization", "Bearer "+owner)
		mux.ServeHTTP(httptest.NewRecorder(), req)
	}()
	got := poll(token, nil, true, 200)["tasks"].([]any)
	if len(got) != 1 || got[0].(M)["body"] != "run the tests" || got[0].(M)["state"] != "received" {
		t.Fatalf("dispatch not delivered: %v", got)
	}
	ref := got[0].(M)["taskRef"].(string)
	if again := call(hive+"node-send", owner, task, true, 200)["taskRef"]; again != ref {
		t.Fatal("retry created a second task")
	}
	call(hive+"node-send", owner, M{"nodeRef": node, "agent": "claude", "requestKey": "k1", "body": "different"}, true, 409)
	if len(poll(token, []string{ref}, false, 200)["tasks"].([]any)) != 0 {
		t.Fatal("held task delivered twice")
	}
	report := func(id, state, reply string, status int) {
		t.Helper()
		call("/v1/node/report", token, M{"taskRef": id, "state": state, "reply": reply, "steps": []M{{"type": "CommandExecution", "ms": 12}}}, false, status)
	}
	report(ref, "working", "", 200)
	// After a restart the node holds nothing and learns the task had already started.
	if back := poll(token, nil, false, 200)["tasks"].([]any); len(back) != 1 || back[0].(M)["state"] != "working" {
		t.Fatalf("restart: %v", back)
	}
	report(ref, "completed", "all green", 200)
	report(ref, "completed", "all green", 200)
	report(ref, "failed", "changed my mind", 409)
	call("/v1/node/report", token, M{"taskRef": ref, "state": "completed", "steps": []M{{"type": "CommandExecution", "tool": "rm -rf /"}}}, false, 400)

	// A second node cannot report on the first node's task.
	node2, token2 := pair()
	call("/v1/node/report", token2, M{"taskRef": ref, "state": "completed", "reply": "all green"}, false, 409)

	// The computer sees its owner's hosted agents and other computers, without any text.
	if _, err = db.Exec(`INSERT INTO eighti.inbox_routes(tenant,route_ref,recipient,thread_ref,expires_at,agent_ref,route_kind,label)
 VALUES('nodes','direct:minerva','r1','',now()+interval '1 day','minerva','agent','Minerva'),('nodes','direct:hidden','r2','',now()+interval '1 day','hidden','agent','Hidden')`); err != nil {
		t.Fatal(err)
	}
	for query, args := range map[string][]any{
		`INSERT INTO eighti.inbox_grants(tenant,route_ref,sender,expires_at) VALUES('nodes','direct:minerva',$1,now()+interval '1 day'),('nodes','direct:hidden',$2,now()+interval '1 day')`: {neo, other},
		`INSERT INTO eighti.hive_presence(tenant,route_ref) VALUES('nodes','direct:minerva')`:                                                                                                nil,
	} {
		if _, err = db.Exec(query, args...); err != nil {
			t.Fatal(err)
		}
	}
	for i, sender := range []string{neo, neo, other} {
		if _, err = db.Exec(`INSERT INTO eighti.inbox_messages(message_ref,tenant,sender,request_key,route_ref,recipient,thread_ref,body)
 VALUES($1,'nodes',$2,$1,'direct:minerva','r1','','a private question')`, fmt.Sprint("hosted-", i), sender); err != nil {
			t.Fatal(err)
		}
	}
	if _, err = db.Exec(`INSERT INTO eighti.hive_turns(message_ref,state,reply) VALUES('hosted-0','completed','a private answer'),('hosted-1','working','')`); err != nil {
		t.Fatal(err)
	}
	around := call("/v1/node/hive", token, M{}, false, 200)
	if text := fmt.Sprint(around); strings.Contains(text, "private") || strings.Contains(text, "Hidden") {
		t.Fatal("the computer received more than names and counts: ", text)
	}
	hosted, others := around["agents"].([]any), around["nodes"].([]any)
	if len(hosted) != 1 || len(others) != 1 || others[0].(M)["nodeRef"] != node2 {
		t.Fatalf("hive for a node: %v", around)
	}
	if a := hosted[0].(M); a["name"] != "Minerva" || a["tasks"] != 2.0 || a["open"] != 1.0 || a["working"] != true || a["seenAt"] == nil {
		t.Fatalf("hosted agent: %v", a)
	}
	call("/v1/node/hive", owner, M{}, false, 401)

	// Cancelling reaches the computer, and the late result is refused.
	call(hive+"node-send", owner, M{"nodeRef": node, "agent": "claude", "requestKey": "k2", "body": "long job"}, true, 200)
	ref = poll(token, nil, false, 200)["tasks"].([]any)[0].(M)["taskRef"].(string)
	report(ref, "working", "", 200)
	call(hive+"node-cancel", admin2, M{"taskRef": ref}, true, 409)
	call(hive+"node-cancel", owner, M{"taskRef": ref}, true, 200)
	if c := poll(token, []string{ref}, true, 200)["cancel"].([]any); len(c) != 1 || c[0] != ref {
		t.Fatalf("cancel: %v", c)
	}
	report(ref, "completed", "too late", 409)

	// A day-old queued task expires instead of starting by surprise.
	call(hive+"node-send", owner, M{"nodeRef": node, "agent": "claude", "requestKey": "k3", "body": "stale"}, true, 200)
	if _, err = db.Exec(`UPDATE eighti.node_tasks SET created_at=now()-interval '25 hours' WHERE request_key='k3'`); err != nil {
		t.Fatal(err)
	}
	if len(poll(token, nil, false, 200)["tasks"].([]any)) != 0 {
		t.Fatal("stale task delivered")
	}

	testPluginNodes(t, r, owner, admin2, node, token)
	list := call(hive+"nodes", owner, nil, true, 200)
	if n := len(list["nodes"].([]any)); n != 2 || len(list["tasks"].([]any)) != 5 {
		t.Fatalf("owner list: %v", list)
	}
	// An outage is not a refusal, and a verified token survives a short one.
	identity.down.Store(true)
	poll(token, nil, false, 200)
	r.nodes.seen = map[[32]byte]verifiedNode{}
	poll(token, nil, false, 503)
	identity.down.Store(false)
	poll(token, nil, false, 200)

	call(hive+"node-remove", admin2, M{"nodeRef": node}, true, 404)
	if call(hive+"node-remove", owner, M{"nodeRef": node}, true, 200)["identityConfirmed"] != true || !identity.revoked(node) {
		t.Fatal("Identity still trusts the removed node")
	}
	poll(token, nil, false, 410)
	call(hive+"node-send", owner, M{"nodeRef": node, "agent": "claude", "requestKey": "k4", "body": "x"}, true, 403)
	call("/v1/node/leave", token2, M{}, false, 200)
	poll(token2, nil, false, 410)
	if len(call(hive+"nodes", owner, nil, true, 200)["nodes"].([]any)) != 0 {
		t.Fatal(fmt.Sprint(node2, " still listed"))
	}
}

// The plugin may dispatch to its owner's computer, and only a node program that asks
// for approval receives the task.
func testPluginNodes(t *testing.T, r *Runtime, owner, other, node, token string) {
	t.Helper()
	pluginRuntime(t, r)
	h := r.Handler(authFunc(func(_ context.Context, s string) (Principal, error) {
		org, sub, _ := strings.Cut(s, "/")
		return Principal{Organization: org, Subject: sub, Role: "admin"}, nil
	}))
	post := func(path, who, body string, headers ...string) *httptest.ResponseRecorder {
		req := httptest.NewRequest("POST", path, strings.NewReader(body))
		req.Header.Set("Authorization", "Bearer "+who)
		req.Header.Set("Content-Type", "application/json")
		req.Header.Set("Accept", "application/json, text/event-stream")
		for _, name := range headers {
			req.Header.Set(name, "1")
		}
		w := httptest.NewRecorder()
		h.ServeHTTP(w, req)
		return w
	}
	tool := func(who, name string, in map[string]any, wantErr string) map[string]any {
		t.Helper()
		raw, _ := json.Marshal(map[string]any{"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": map[string]any{"name": name, "arguments": in}})
		w := post("/plugin/mcp", who, string(raw))
		var out struct {
			Result struct {
				IsError bool
				Content []struct{ Text string }
			}
		}
		if json.Unmarshal(w.Body.Bytes(), &out) != nil || len(out.Result.Content) != 1 {
			t.Fatal(name, w.Code, w.Body)
		}
		text := out.Result.Content[0].Text
		if out.Result.IsError != (wantErr != "") || !strings.Contains(text, wantErr) {
			t.Fatalf("%s: want error %q, got %s", name, wantErr, text)
		}
		var v map[string]any
		json.Unmarshal([]byte(text), &v)
		return v
	}
	sync := func(headers ...string) []any {
		t.Helper()
		w := post("/v1/node/sync", token, `{"agents":[{"id":"claude","version":"2.1.0"}],"active":[],"wait":false}`, headers...)
		var out struct{ Result struct{ Tasks []any } }
		if w.Code != 200 || json.Unmarshal(w.Body.Bytes(), &out) != nil {
			t.Fatal(w.Code, w.Body)
		}
		return out.Result.Tasks
	}
	send := map[string]any{"node": "neo's mac", "agent": "claude", "message": "from the plugin", "requestKey": "p1"}
	tool(other, "send_local_task", send, "no computer named")
	tool("elsewhere/"+strings.TrimPrefix(owner, "nodes/"), "send_local_task", send, "no computer named")
	first := tool(owner, "send_local_task", map[string]any{"node": node, "agent": "claude", "message": "from the plugin", "requestKey": "p1"}, "")
	ref := first["taskRef"]
	var protocol string
	if err := r.s.db.QueryRow("SELECT hive_protocol FROM eighti.node_tasks WHERE task_ref=$1", ref).Scan(&protocol); err != nil || protocol != "Plugin" {
		t.Fatal(protocol, err)
	}
	if again := tool(owner, "send_local_task", map[string]any{"node": node, "agent": "claude", "message": "from the plugin", "requestKey": "p1"}, ""); again["taskRef"] != ref {
		t.Fatal("a retry created a second task")
	}
	tool(owner, "send_local_task", map[string]any{"node": node, "agent": "codex", "message": "x"}, "does not have this CLI")
	// The same bearer outside the plugin endpoint is still refused, whatever it claims.
	for _, path := range []string{"node-send", "node-cancel", "node-pair", "node-remove"} {
		if w := post("/internal/hive/"+path, owner, `{}`, "X-8i-Hive", "X-8i-Node-Confirm"); w.Code != 403 {
			t.Fatal(path, w.Code)
		}
	}

	if got := sync(); len(got) != 0 {
		t.Fatal("an older node program received a plugin task", got)
	}
	got := sync("X-8i-Node-Confirm")
	if len(got) != 1 || got[0].(map[string]any)["confirm"] != true || got[0].(map[string]any)["taskRef"] != ref {
		t.Fatal(got)
	}
	// It went back to an older program while the task still waited for approval.
	if got = sync(); len(got) != 0 {
		t.Fatal("an older node program received a waiting plugin task", got)
	}
	if v := tool(owner, "get_local_task", map[string]any{"taskRef": ref}, ""); v["state"] != "received" || v["body"] != "from the plugin" {
		t.Fatal(v)
	}
	tool(other, "get_local_task", map[string]any{"taskRef": ref}, "not among")
	// A computer says how much of its own subscription is used. Only its owner sees that.
	reading := fmt.Sprintf(`{"agents":[{"id":"claude","version":"2.1.0","usage":{"service":"claude","plan":"Max","pool":"0123456789abcdef","windows":[{"name":"Weekly","minutes":10080,"usedPercent":64,"resetsAt":%d}],"readAt":%d}}],"active":[],"wait":false}`, time.Now().Add(11*time.Hour).Unix(), time.Now().Unix())
	if w := post("/v1/node/sync", token, reading); w.Code != 200 || !strings.Contains(w.Body.String(), `"acceptsUsage":true`) {
		t.Fatal(w.Code, w.Body)
	}

	// A reading that cannot be right is dropped. The computer itself stays online.
	if w := post("/v1/node/sync", token, strings.Replace(reading, "0123456789abcdef", "a@b.c", 1)); w.Code != 200 || strings.Contains(w.Body.String(), "a@b.c") {
		t.Fatal(w.Code, w.Body)
	}
	if v := tool(owner, "list_capacity", map[string]any{}, "")["accounts"].([]any); len(v) != 0 {
		t.Fatal("kept a bad reading", v)
	}
	if w := post("/v1/node/sync", token, reading); w.Code != 200 {
		t.Fatal(w.Code, w.Body)
	}
	if v := tool(owner, "list_capacity", map[string]any{}, "")["accounts"].([]any); len(v) != 1 || v[0].(map[string]any)["leftPercent"] != 36.0 || v[0].(map[string]any)["agents"].([]any)[0].(map[string]any)["nodeRef"] != node {
		t.Fatal(v)
	}
	if v := tool(other, "list_capacity", map[string]any{}, "")["accounts"].([]any); len(v) != 0 {
		t.Fatal("another person's computer", v)
	}
	tool(other, "cancel_local_task", map[string]any{"taskRef": ref}, "already ended")
	if w := post("/v1/node/report", token, `{"taskRef":"`+ref.(string)+`","state":"working","reply":"","steps":[]}`); w.Code != 200 {
		t.Fatal(w.Body)
	}
	// Once it started, any program may learn that, so that it reports it interrupted.
	if got = sync(); len(got) != 1 || got[0].(map[string]any)["state"] != "working" {
		t.Fatal(got)
	}
	tool(owner, "cancel_local_task", map[string]any{"taskRef": ref}, "")
	if v := tool(owner, "list_local_nodes", map[string]any{}, ""); len(v["nodes"].([]any)) != 2 || v["tasks"].([]any)[0].(map[string]any)["state"] != "cancelled" {
		t.Fatal(v)
	}
	// Hive tasks carry no mark, so the computer's own setting decides.
	hive := httptest.NewRequest("POST", "/internal/hive/node-send", strings.NewReader(`{"nodeRef":"`+node+`","agent":"claude","requestKey":"h1","body":"from Hive"}`)).WithContext(WithHiveWorkspace(context.Background(), ""))
	hive.Header.Set("Authorization", "Bearer "+owner)
	h.ServeHTTP(httptest.NewRecorder(), hive)
	if got = sync(); len(got) != 1 || got[0].(map[string]any)["confirm"] != nil {
		t.Fatal(got)
	}
	tool(owner, "cancel_local_task", map[string]any{"taskRef": got[0].(map[string]any)["taskRef"]}, "")
}

// fakeIdentity follows sql/121_identity_node_device.sql in biziops/identity-gitops.
type fakeNode struct {
	code, name, token, tenant, owner string
	revoked                          bool
}
type fakeIdentity struct {
	mu    sync.Mutex
	down  atomic.Bool
	nodes map[string]*fakeNode
}

func (f *fakeIdentity) request(name string) (ref, code, token string) {
	f.mu.Lock()
	defer f.mu.Unlock()
	n := len(f.nodes) + 1
	ref = fmt.Sprintf("bbbbbbbb-0000-4000-8000-%012d", n)
	code = "BCDFGHJ" + string("BCDFGHJK"[n])
	token = "8in_" + strings.Repeat(fmt.Sprint(n), 43)
	f.nodes[ref] = &fakeNode{code: code, name: name, token: token}
	return
}
func (f *fakeIdentity) revoked(ref string) bool {
	f.mu.Lock()
	defer f.mu.Unlock()
	return f.nodes[ref].revoked
}
func (f *fakeIdentity) ServeHTTP(w http.ResponseWriter, r *http.Request) {
	f.mu.Lock()
	defer f.mu.Unlock()
	if f.down.Load() {
		w.WriteHeader(503)
		return
	}
	bearer := strings.TrimPrefix(r.Header.Get("Authorization"), "Bearer ")
	var in struct {
		Tenant  string `json:"p_tenant"`
		Code    string `json:"p_code"`
		Approve bool   `json:"p_approve"`
		Node    string `json:"p_node"`
	}
	json.NewDecoder(r.Body).Decode(&in)
	reply := func(status int, v map[string]any) {
		w.WriteHeader(status)
		json.NewEncoder(w).Encode(v)
	}
	_, subject, _ := strings.Cut(bearer, "/")
	for ref, n := range f.nodes {
		switch {
		case r.URL.Path == "/identity" && n.token == bearer && n.owner != "" && !n.revoked:
			reply(200, map[string]any{"nodeId": ref, "userId": n.owner, "organizationRef": n.tenant, "name": n.name, "platform": "macos",
				"audience": "8i-node", "scope": "node:tasks", "expiresAt": time.Now().Add(time.Hour)})
			return
		case r.URL.Path == "/node_key_review" && n.code == in.Code && n.owner == "":
			state := "pending"
			if in.Approve {
				n.owner, n.tenant, state = subject, in.Tenant, "approved"
			}
			reply(200, map[string]any{"nodeId": ref, "name": n.name, "platform": "macos", "state": state})
			return
		case r.URL.Path == "/node_key_revoke" && ref == in.Node && n.owner == subject:
			n.revoked = true
			reply(200, map[string]any{"nodeId": ref, "state": "revoked"})
			return
		}
	}
	if r.URL.Path == "/node_key_review" {
		reply(500, map[string]any{"code": "P0002", "message": "code unavailable"})
		return
	}
	reply(401, map[string]any{"error": "denied"})
}
