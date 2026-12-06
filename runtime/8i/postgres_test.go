package eighti

import (
	"context"
	"database/sql"
	"encoding/json"
	"github.com/modelcontextprotocol/go-sdk/mcp"
	"net/http"
	"net/http/httptest"
	"os"
	"strings"
	"sync"
	"sync/atomic"
	"testing"
	"time"
)

func TestPostgreSQLWorkflowLifecycle(t *testing.T) {
	dsn := os.Getenv("EIGHTI_TEST_DATABASE_URL")
	if dsn == "" {
		t.Skip("explicit disposable PostgreSQL DSN required")
	}
	ctx := context.Background()
	db, e := sql.Open("pgx", dsn)
	if e != nil {
		t.Fatal(e)
	}
	defer db.Close()
	var databaseName string
	if e = db.QueryRow("SELECT current_database()").Scan(&databaseName); e != nil || databaseName != "eighti_test" {
		t.Fatal("disposable database required")
	}
	if _, e = db.Exec("CREATE TABLE eighti.forbidden_runtime_ddl(id integer)"); e == nil {
		t.Fatal("runtime DDL unexpectedly allowed")
	}
	e = nil
	r, e := Open(ctx, dsn)
	if e != nil {
		t.Fatal(e)
	}
	defer r.Close()
	v, e := r.s.submit(request{Tenant: "customer", Subject: "owner", Name: "review-flow", Description: "review this", Workflow: "inspect only", Visibility: "personal"}, false)
	if e != nil {
		t.Fatal(e)
	}
	ref := v.(skill).Ref
	if _, e = r.s.load(request{Tenant: "customer", Subject: "owner", SkillRef: ref, Instruction: "inspect"}); e == nil {
		t.Fatal("draft visible")
	}
	// Independent review is authorized and scoped in the product HTTP route.
	auth := authFunc(func(context.Context, string) (Principal, error) {
		return Principal{"reviewer", "customer", "admin"}, nil
	})
	w := httptest.NewRecorder()
	req := httptest.NewRequest("POST", "/v1/workflows/review", strings.NewReader(`{"skillRef":"`+ref+`","publish":true}`))
	req.Header.Set("Authorization", "Bearer fixture")
	r.Handler(auth).ServeHTTP(w, req)
	if w.Code != 200 {
		t.Fatalf("review %d %s", w.Code, w.Body.String())
	}
	r.Close()
	r, e = Open(ctx, dsn)
	if e != nil {
		t.Fatal(e)
	}
	defer r.Close()
	if _, e = r.s.load(request{Tenant: "customer", Subject: "owner", SkillRef: ref, Instruction: "inspect"}); e != nil {
		t.Fatal(e)
	}
	for _, p := range []request{{Tenant: "customer", Subject: "other"}, {Tenant: "elsewhere", Subject: "owner"}} {
		p.SkillRef = ref
		p.Instruction = "inspect"
		if _, e = r.s.load(p); e == nil {
			t.Fatal("private workflow leaked")
		}
	}
	data, e := r.s.search(request{Tenant: "customer", Subject: "owner", Query: "review"})
	if e != nil {
		t.Fatal(e)
	}
	raw, _ := json.Marshal(data)
	if !strings.Contains(string(raw), ref) {
		t.Fatal("published workflow missing")
	}
}

type authFunc func(context.Context, string) (Principal, error)

func (f authFunc) Authenticate(c context.Context, s string) (Principal, error) { return f(c, s) }

var _ http.Handler

type bearerTransport struct{ token string }

func (b bearerTransport) RoundTrip(req *http.Request) (*http.Response, error) {
	r := req.Clone(req.Context())
	r.Header = req.Header.Clone()
	r.Header.Set("Authorization", "Bearer "+b.token)
	return http.DefaultTransport.RoundTrip(r)
}
func TestPostgreSQLRealMCPFiveTools(t *testing.T) {
	dsn := os.Getenv("EIGHTI_TEST_DATABASE_URL")
	if dsn == "" {
		t.Skip("explicit disposable PostgreSQL DSN required")
	}
	ctx := context.Background()
	r, e := Open(ctx, dsn)
	if e != nil {
		t.Fatal(e)
	}
	defer r.Close()
	auth := authFunc(func(_ context.Context, token string) (Principal, error) {
		p := Principal{token, "customer", "operator"}
		if token == "reviewer" {
			p.Role = "admin"
		}
		if token == "foreign" {
			p.Organization = "foreign"
		}
		return p, nil
	})
	server := httptest.NewServer(r.Handler(auth))
	defer server.Close()
	client := &http.Client{Transport: bearerTransport{"mcp-owner"}}
	session, e := mcp.NewClient(&mcp.Implementation{Name: "acceptance", Version: "1"}, nil).Connect(ctx, &mcp.StreamableClientTransport{Endpoint: server.URL + "/mcp", HTTPClient: client, DisableStandaloneSSE: true}, nil)
	if e != nil {
		t.Fatal(e)
	}
	defer session.Close()
	tools, e := session.ListTools(ctx, nil)
	if e != nil || len(tools.Tools) != 5 {
		t.Fatalf("discovery %v", e)
	}
	call := func(name string, args map[string]any) *mcp.CallToolResult {
		v, e := session.CallTool(ctx, &mcp.CallToolParams{Name: name, Arguments: args})
		if e != nil || v.IsError {
			t.Fatalf("%s: %v %+v", name, e, v)
		}
		return v
	}
	call("agent_session_describe", map[string]any{"displayName": "Customer Agent", "activityCategory": "review"})
	directory := call("agent_directory_list", map[string]any{})
	raw, _ := json.Marshal(directory)
	if !strings.Contains(string(raw), "Customer Agent") {
		t.Fatalf("directory %s", raw)
	}
	draft := call("dynamic_skill_submit", map[string]any{"name": "mcp-acceptance", "description": "MCP accepted workflow", "workflow": "inspect safely", "visibility": "personal"})
	var data struct {
		SkillRef string `json:"skillRef"`
	}
	encoded, _ := json.Marshal(draft.StructuredContent)
	json.Unmarshal(encoded, &data)
	if data.SkillRef == "" {
		t.Fatalf("draft %s", encoded)
	}
	req, _ := http.NewRequest("POST", server.URL+"/v1/workflows/review", strings.NewReader(`{"skillRef":"`+data.SkillRef+`","publish":true}`))
	req.Header.Set("Authorization", "Bearer reviewer")
	res, e := server.Client().Do(req)
	if e != nil {
		t.Fatal(e)
	}
	res.Body.Close()
	if res.StatusCode != 200 {
		t.Fatal(res.StatusCode)
	}
	call("dynamic_skill_search", map[string]any{"query": "MCP accepted"})
	call("dynamic_skill_load", map[string]any{"skillRef": data.SkillRef, "instruction": "inspect"})
}

func TestPostgreSQLMutationJournalUniqueAuthority(t *testing.T) {
	dsn := os.Getenv("EIGHTI_TEST_DATABASE_URL")
	if dsn == "" {
		t.Skip("explicit disposable PostgreSQL required")
	}
	ctx := context.Background()
	r, e := Open(ctx, dsn)
	if e != nil {
		t.Fatal(e)
	}
	journal := r.MutationJournal()
	plan := MutationPlan{Hash: strings.Repeat("a", 64), Tenant: "customer", Subject: "author", Connection: "mail", Account: "account", Operation: "send", Arguments: map[string]any{"body": "private business text"}, ExpiresAt: time.Now().UTC().Add(time.Minute)}
	if e = journal.Save(ctx, plan); e != nil {
		t.Fatal(e)
	}
	if _, e = journal.Claim(ctx, plan.Hash, "journal-key-0001", "foreign", "author"); e == nil {
		t.Fatal("cross-org claim")
	}
	var winners atomic.Int64
	var wg sync.WaitGroup
	for i := 0; i < 8; i++ {
		wg.Add(1)
		go func() {
			defer wg.Done()
			if _, err := journal.Claim(ctx, plan.Hash, "journal-key-0001", "customer", "author"); err == nil {
				winners.Add(1)
			}
		}()
	}
	wg.Wait()
	if winners.Load() != 1 {
		t.Fatal(winners.Load())
	}
	r.Close()
	r, e = Open(ctx, dsn)
	if e != nil {
		t.Fatal(e)
	}
	defer r.Close()
	journal = r.MutationJournal()
	if _, e = journal.Claim(ctx, plan.Hash, "journal-key-0001", "customer", "author"); e == nil {
		t.Fatal("restart reissued authority")
	}
	if e = journal.Finish(ctx, plan.Hash, "draft_created", map[string]any{"draftId": "opaque-draft"}); e != nil {
		t.Fatal(e)
	}
	if e = journal.Finish(ctx, plan.Hash, "submitted", map[string]any{"submissionId": "opaque-submission"}); e != nil {
		t.Fatal(e)
	}
	if e = journal.Finish(ctx, plan.Hash, "submitted", nil); e == nil {
		t.Fatal("terminal receipt rewritten")
	}
}
