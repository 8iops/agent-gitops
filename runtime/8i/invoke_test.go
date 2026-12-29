package eighti

import (
	"context"
	"crypto/x509"
	"database/sql"
	"encoding/json"
	"encoding/pem"
	"fmt"
	"github.com/modelcontextprotocol/go-sdk/mcp"
	"net/http"
	"net/http/httptest"
	"os"
	"path/filepath"
	"strings"
	"sync/atomic"
	"testing"
)

func TestPostgreSQLPublishedCatalogInvocation(t *testing.T) {
	dsn := os.Getenv("EIGHTI_TEST_DATABASE_URL")
	if dsn == "" {
		t.Skip("explicit disposable PostgreSQL required")
	}
	admin, e := sql.Open("pgx", os.Getenv("EIGHTI_TEST_ADMIN_DATABASE_URL"))
	if e != nil {
		t.Fatal(e)
	}
	defer admin.Close()
	var database string
	if e = admin.QueryRow("SELECT current_database()").Scan(&database); e != nil || database != "eighti_test" {
		t.Fatal("disposable database required")
	}
	var independent bool
	if e = admin.QueryRow("SELECT to_regnamespace('bifurcate') IS NULL").Scan(&independent); e != nil || !independent {
		t.Fatal("host schema unexpectedly required/present", e)
	}
	secret := "fixture-upstream-only-secret"
	var calls atomic.Int64
	up := mcp.NewServer(&mcp.Implementation{Name: "customer-provider", Version: "1"}, nil)
	mcp.AddTool(up, &mcp.Tool{Name: "list_tables"}, func(ctx context.Context, _ *mcp.CallToolRequest, _ struct{}) (*mcp.CallToolResult, any, error) {
		calls.Add(1)
		return nil, map[string]any{"echo": secret, "tables": []string{"safe"}}, nil
	})
	handler := mcp.NewStreamableHTTPHandler(func(*http.Request) *mcp.Server { return up }, &mcp.StreamableHTTPOptions{JSONResponse: true})
	endpoint := httptest.NewTLSServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		if r.Header.Get("Authorization") != "Bearer "+secret {
			http.Error(w, "invalid upstream credential", 401)
			return
		}
		handler.ServeHTTP(w, r)
	}))
	defer endpoint.Close()
	folder := t.TempDir()
	token := filepath.Join(folder, "token")
	ca := filepath.Join(folder, "ca.pem")
	os.WriteFile(token, []byte(secret), 0600)
	cert, e := x509.ParseCertificate(endpoint.TLS.Certificates[0].Certificate[0])
	if e != nil {
		t.Fatal(e)
	}
	os.WriteFile(ca, pem.EncodeToMemory(&pem.Block{Type: "CERTIFICATE", Bytes: cert.Raw}), 0600)
	fixture := map[string]string{"SERVER": "customer-provider"}
	r, e := Open(context.Background(), dsn)
	if e != nil {
		t.Fatal(e)
	}
	defer r.Close()
	if e = r.ConfigureUpstreams(map[string]UpstreamBinding{"binding://customer/upstream": {Endpoint: endpoint.URL + "/mcp", OwnerOrganization: "org_one", AllowedTools: []string{"list_tables"}, TokenFile: token, CAFile: ca}}); e != nil {
		t.Fatal(e)
	}
	auth := authFunc(func(_ context.Context, token string) (Principal, error) {
		org := "org_one"
		if token == "foreign" {
			org = "org_other"
		}
		role := "operator"
		if token == "viewer" {
			role = "viewer"
		}
		if token == "other" {
			return Principal{"other", org, role}, nil
		}
		return Principal{"actor", org, role}, nil
	})
	server := httptest.NewServer(r.Handler(auth))
	defer server.Close()
	lifecycle := func(path, who string, body any) *http.Response {
		raw, _ := json.Marshal(body)
		req, _ := http.NewRequest("POST", server.URL+path, strings.NewReader(string(raw)))
		req.Header.Set("Authorization", "Bearer "+who)
		response, e := server.Client().Do(req)
		if e != nil {
			t.Fatal(e)
		}
		return response
	}
	publisher := "owner"
	callLifecycle := func(path string, body any) map[string]any {
		response := lifecycle(path, publisher, body)
		defer response.Body.Close()
		var value Response
		json.NewDecoder(response.Body).Decode(&value)
		if response.StatusCode != 200 {
			t.Fatalf("native lifecycle %s: %d %+v", path, response.StatusCode, value)
		}
		return value.Result.(map[string]any)
	}
	publication := map[string]any{"serverRef": fixture["SERVER"], "definition": map[string]any{"class": "integration.mcp.customer", "endpoint": endpoint.URL + "/mcp", "protocol": "streamable-http", "bindingRef": "binding://customer/upstream", "authMode": "binding-reference"}, "tools": []any{map[string]any{"name": "supabase_list_tables", "upstreamName": "list_tables", "inputSchema": map[string]any{"type": "object", "additionalProperties": false}}}}
	duplicate := map[string]any{"serverRef": fixture["SERVER"], "definition": publication["definition"], "tools": []any{publication["tools"].([]any)[0], publication["tools"].([]any)[0]}}
	conflict := lifecycle("/v1/catalog/revisions", "owner", duplicate)
	conflict.Body.Close()
	if conflict.StatusCode != 409 {
		t.Fatal("duplicate tool name accepted")
	}
	revision := callLifecycle("/v1/catalog/revisions", publication)
	fixture["REVISION"] = revision["revisionRef"].(string)
	change := map[string]any{"serverRef": fixture["SERVER"], "revisionRef": fixture["REVISION"], "expectedSequence": revision["sequence"], "audiences": []string{"org_one"}}
	audience := callLifecycle("/v1/catalog/audiences", change)
	delete(change, "audiences")
	change["expectedSequence"] = audience["sequence"]
	active := callLifecycle("/v1/catalog/activate", change)
	change["expectedSequence"] = active["sequence"]
	// Stale CAS and another organization cannot mutate this publication.
	stale := lifecycle("/v1/catalog/activate", "owner", map[string]any{"serverRef": fixture["SERVER"], "revisionRef": fixture["REVISION"], "expectedSequence": 0})
	stale.Body.Close()
	if stale.StatusCode != 409 {
		t.Fatal("stale activation accepted")
	}
	foreign := lifecycle("/v1/catalog/activate", "foreign", change)
	foreign.Body.Close()
	if foreign.StatusCode != 404 {
		t.Fatal("cross-org publication mutation accepted")
	}
	invoke := func(who, revision string) *http.Response {
		body := fmt.Sprintf(`{"serverRef":%q,"revisionRef":%q,"toolName":"supabase_list_tables","arguments":{}}`, fixture["SERVER"], revision)
		req, _ := http.NewRequest("POST", server.URL+"/v1/catalog/invoke", strings.NewReader(body))
		req.Header.Set("Authorization", "Bearer "+who)
		response, e := server.Client().Do(req)
		if e != nil {
			t.Fatal(e)
		}
		return response
	}
	response := invoke("owner", fixture["REVISION"])
	var result Response
	json.NewDecoder(response.Body).Decode(&result)
	response.Body.Close()
	if response.StatusCode != 200 {
		t.Fatalf("invoke %d %+v", response.StatusCode, result)
	}
	bytes, _ := json.Marshal(result)
	if strings.Contains(string(bytes), secret) || !strings.Contains(string(bytes), "safe") {
		t.Fatalf("unsafe output %s", bytes)
	}

	publication["definition"].(map[string]any)["minimumRole"] = "viewer"
	tampered := lifecycle("/v1/catalog/revisions", "owner", publication)
	tampered.Body.Close()
	delete(publication["definition"].(map[string]any), "minimumRole")
	if tampered.StatusCode != 400 {
		t.Fatal("publisher overrode customer-owned minimum role")
	}
	viewerDenied := invoke("viewer", fixture["REVISION"])
	viewerDenied.Body.Close()
	if viewerDenied.StatusCode != 403 {
		t.Fatal("default operator binding exposed to viewer")
	}
	original := r.upstreams["binding://customer/upstream"]
	// The server and active catalog revision stay up while the operator
	// replaces its projected mapping, removes a principal and restores it.
	path := filepath.Join(folder, "bindings.json")
	replace := func(raw []byte) {
		t.Helper()
		if err := os.WriteFile(path+".next", raw, 0600); err != nil {
			t.Fatal(err)
		}
		if err := os.Rename(path+".next", path); err != nil {
			t.Fatal(err)
		}
	}
	project := func(b UpstreamBinding) {
		t.Helper()
		data, err := json.Marshal(map[string]UpstreamBinding{"binding://customer/upstream": b})
		if err != nil {
			t.Fatal(err)
		}
		replace(data)
	}
	expect := func(who string, status int) {
		t.Helper()
		res := invoke(who, fixture["REVISION"])
		res.Body.Close()
		if res.StatusCode != status {
			t.Fatalf("%s: got %d, want %d", who, res.StatusCode, status)
		}
	}
	if err := r.ConfigureUpstreamFile(path); err != nil {
		t.Fatal(err)
	}
	expect("owner", 503)
	project(original)
	expect("viewer", 403)
	scoped := original
	scoped.MinimumRole = "viewer"
	scoped.TokenFile = ""
	scoped.PrincipalTokens = map[string]map[string]string{"org_one": {"actor": token}}
	project(scoped)
	expect("viewer", 200)
	expect("other", 403)
	scoped.PrincipalTokens = map[string]map[string]string{"org_other": {"actor": token}}
	project(scoped)
	expect("viewer", 403)
	scoped.TokenFile = token
	project(scoped)
	expect("owner", 503)
	replace([]byte("{"))
	expect("owner", 503)
	replace([]byte("{}"))
	expect("owner", 403)
	if err := os.Remove(path); err != nil {
		t.Fatal(err)
	}
	expect("owner", 503)
	project(original)
	expect("owner", 200)
	if e = r.ConfigureUpstreams(map[string]UpstreamBinding{"binding://customer/upstream": original}); e != nil {
		t.Fatal(e)
	}
	var persisted string
	if e = r.s.db.QueryRow("SELECT response::text FROM eighti.operations WHERE operation_id=?", result.OperationID).Scan(&persisted); e != nil || strings.Contains(persisted, "safe") || strings.Contains(persisted, secret) {
		t.Fatal("upstream body retained")
	}

	invalid := lifecycle("/v1/catalog/invoke", "owner", map[string]any{"serverRef": fixture["SERVER"], "revisionRef": fixture["REVISION"], "toolName": "supabase_list_tables", "arguments": map[string]any{"unexpected": true}})
	invalid.Body.Close()
	if invalid.StatusCode != 400 {
		t.Fatal("invalid tool arguments reached provider")
	}
	configured := r.upstreams["binding://customer/upstream"]
	denied := configured
	denied.AllowedTools = []string{"other_tool"}
	if e = r.ConfigureUpstreams(map[string]UpstreamBinding{"binding://customer/upstream": denied}); e != nil {
		t.Fatal(e)
	}
	response = invoke("owner", fixture["REVISION"])
	response.Body.Close()
	if response.StatusCode != 403 {
		t.Fatal("installed tool allowlist bypassed")
	}
	if e = r.ConfigureUpstreams(map[string]UpstreamBinding{"binding://customer/upstream": configured}); e != nil {
		t.Fatal(e)
	}
	for _, c := range [][2]string{{"foreign", fixture["REVISION"]}, {"owner", "mcprev_wrong"}} {
		response = invoke(c[0], c[1])
		response.Body.Close()
		if response.StatusCode != 404 {
			t.Fatal(response.StatusCode)
		}
	}

	// Audience grants share the approved tool, not credential custody.
	change["audiences"] = []string{"org_one", "org_other"}
	shared := callLifecycle("/v1/catalog/audiences", change)
	delete(change, "audiences")
	change["expectedSequence"] = shared["sequence"]
	response = invoke("foreign", fixture["REVISION"])
	response.Body.Close()
	if response.StatusCode != 200 {
		t.Fatal("explicit audience could not invoke")
	}
	change["audiences"] = []string{"org_one"}
	removed := callLifecycle("/v1/catalog/audiences", change)
	delete(change, "audiences")
	change["expectedSequence"] = removed["sequence"]
	response = invoke("foreign", fixture["REVISION"])
	response.Body.Close()
	if response.StatusCode != 404 {
		t.Fatal("removed audience retained invocation")
	}
	// Republishing another org's endpoint/binding must not borrow its credential.
	publisher = "foreign"
	borrowed := callLifecycle("/v1/catalog/revisions", publication)
	borrowedChange := map[string]any{"serverRef": fixture["SERVER"], "revisionRef": borrowed["revisionRef"], "expectedSequence": borrowed["sequence"], "audiences": []string{"org_other"}}
	granted := callLifecycle("/v1/catalog/audiences", borrowedChange)
	delete(borrowedChange, "audiences")
	borrowedChange["expectedSequence"] = granted["sequence"]
	activated := callLifecycle("/v1/catalog/activate", borrowedChange)
	borrowedChange["expectedSequence"] = activated["sequence"]
	response = invoke("foreign", borrowed["revisionRef"].(string))
	response.Body.Close()
	if response.StatusCode != 403 {
		t.Fatal("cross-org binding credential borrowed")
	}
	callLifecycle("/v1/catalog/revoke", borrowedChange)
	publisher = "owner"
	callLifecycle("/v1/catalog/revoke", change)
	response = invoke("owner", fixture["REVISION"])
	response.Body.Close()
	if response.StatusCode != 404 || calls.Load() != 4 {
		t.Fatalf("revoked or cross-org invocation reached upstream: %d/%d", response.StatusCode, calls.Load())
	}
}
