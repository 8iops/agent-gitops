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
	raw, e := os.ReadFile("../../operations/migrations/catalog-audience-v3/fixture.json")
	if e != nil {
		t.Fatal(e)
	}
	var fixture map[string]string
	json.Unmarshal(raw, &fixture)
	payload := strings.NewReplacer("https://mcp.supabase.com/mcp", endpoint.URL+"/mcp", "oauth-forward", "binding-reference", "oauthcl_abcdefghijklmnop", "binding://customer/upstream").Replace(fixture["submission"])
	exec := func(q string) {
		if _, e = admin.Exec(q); e != nil {
			t.Fatal(e)
		}
	}
	exec(fmt.Sprintf("SELECT * FROM bifurcate_api.submit_mcp_server_revision('org_one','%s',%s)", fixture["REQUESTOR"], payload))
	exec(fmt.Sprintf("SELECT * FROM bifurcate_api.request_mcp_catalog_registration('%s','org_one','%s','%s','%s','independent-proxy','%s','binding://customer/upstream')", fixture["REGISTRATION"], fixture["SERVER"], fixture["REVISION"], fixture["REQUESTOR"], fixture["DIGEST"]))
	for _, transition := range [][2]string{{"requested", "validated"}, {"validated", "approved"}, {"approved", "published"}} {
		exec(fmt.Sprintf("SELECT * FROM bifurcate_api.transition_mcp_catalog_registration('%s','%s','%s','%s',null)", fixture["REGISTRATION"], transition[0], transition[1], fixture["REVIEWER"]))
	}
	exec(fmt.Sprintf("SELECT * FROM bifurcate_api.activate_mcp_catalog_revision('%s','%s')", fixture["REGISTRATION"], fixture["REVIEWER"]))
	r, e := Open(context.Background(), dsn)
	if e != nil {
		t.Fatal(e)
	}
	defer r.Close()
	if e = r.ConfigureUpstreams(map[string]UpstreamBinding{"binding://customer/upstream": {Endpoint: endpoint.URL + "/mcp", TokenFile: token, CAFile: ca}}); e != nil {
		t.Fatal(e)
	}
	auth := authFunc(func(_ context.Context, token string) (Principal, error) {
		org := "org_one"
		if token == "foreign" {
			org = "org_other"
		}
		return Principal{"actor", org, "operator"}, nil
	})
	server := httptest.NewServer(r.Handler(auth))
	defer server.Close()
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
	var persisted string
	if e = r.s.db.QueryRow("SELECT response::text FROM eighti.operations WHERE operation_id=?", result.OperationID).Scan(&persisted); e != nil || strings.Contains(persisted, "safe") || strings.Contains(persisted, secret) {
		t.Fatal("upstream body retained")
	}
	for _, c := range [][2]string{{"foreign", fixture["REVISION"]}, {"owner", "mcprev_wrong"}} {
		response = invoke(c[0], c[1])
		response.Body.Close()
		if response.StatusCode != 404 {
			t.Fatal(response.StatusCode)
		}
	}
	exec(fmt.Sprintf("SELECT * FROM bifurcate_api.transition_mcp_catalog_registration('%s','published','revoked','%s','contract revoke')", fixture["REGISTRATION"], fixture["REVIEWER"]))
	response = invoke("owner", fixture["REVISION"])
	response.Body.Close()
	if response.StatusCode != 404 || calls.Load() != 1 {
		t.Fatalf("revoked or cross-org invocation reached upstream: %d/%d", response.StatusCode, calls.Load())
	}
}
