package catalogadapter

import (
	"context"
	"database/sql"
	"encoding/json"
	"errors"
	"fmt"
	"net"
	"net/http/httptest"
	"os"
	"os/exec"
	"path/filepath"
	"strings"
	"testing"

	eighti "github.com/8iops/agent-gitops/runtime/8i"
	_ "github.com/jackc/pgx/v5/stdlib"
)

type authFunc func(context.Context, string) (eighti.Principal, error)

func (f authFunc) Authenticate(c context.Context, s string) (eighti.Principal, error) { return f(c, s) }

func postgres(t *testing.T) (*sql.DB, *sql.DB) {
	t.Helper()
	out, err := exec.Command("pg_config", "--bindir").Output()
	if err != nil {
		t.Fatal("disposable PostgreSQL tools required")
	}
	bin := strings.TrimSpace(string(out))
	dir := t.TempDir()
	if err = exec.Command(filepath.Join(bin, "initdb"), "-D", dir, "-A", "trust", "-U", "postgres", "--no-locale").Run(); err != nil {
		t.Fatal("disposable PostgreSQL initialization failed")
	}
	listener, err := net.Listen("tcp", "127.0.0.1:0")
	if err != nil {
		t.Fatal(err)
	}
	port := listener.Addr().(*net.TCPAddr).Port
	listener.Close()
	if err = exec.Command(filepath.Join(bin, "pg_ctl"), "-D", dir, "-l", filepath.Join(dir, "server.log"), "-o", fmt.Sprintf("-F -h 127.0.0.1 -p %d -k ''", port), "-w", "start").Run(); err != nil {
		t.Fatal("disposable PostgreSQL startup failed")
	}
	t.Cleanup(func() {
		if exec.Command(filepath.Join(bin, "pg_ctl"), "-D", dir, "-m", "immediate", "-w", "stop").Run() != nil {
			t.Error("disposable PostgreSQL cleanup failed")
		}
	})
	open := func(user string) *sql.DB {
		db, e := sql.Open("pgx", fmt.Sprintf("postgres://%s@127.0.0.1:%d/postgres?sslmode=disable", user, port))
		if e != nil {
			t.Fatal(e)
		}
		t.Cleanup(func() { db.Close() })
		return db
	}
	admin := open("postgres")
	mustSQL(t, admin, `create role re8ch_billing_owner; create role re8ch_billing_migrator; create role billing_commerce_runtime; grant re8ch_billing_owner to re8ch_billing_migrator; grant billing_commerce_runtime to re8ch_billing_migrator with admin option; alter database postgres owner to re8ch_billing_owner;`)
	for _, path := range []string{"fixtures/catalog-v2.sql", "catalog-audience-v3/migration.sql"} {
		raw, e := os.ReadFile(filepath.Join("../../../operations/migrations", path))
		if e != nil {
			t.Fatal(e)
		}
		mustSQL(t, admin, string(raw))
	}
	mustSQL(t, admin, `create role adapter_read login; grant usage on schema bifurcate to adapter_read; grant select on bifurcate.active_mcp_catalog to adapter_read;`)
	return admin, open("adapter_read")
}

func mustSQL(t *testing.T, db *sql.DB, q string, args ...any) {
	t.Helper()
	if _, err := db.Exec(q, args...); err != nil {
		t.Fatal(err)
	}
}

func TestExistingBifurcateLifecycleAndHTTP(t *testing.T) {
	admin, db := postgres(t)
	raw, err := os.ReadFile("../../../operations/migrations/catalog-audience-v3/fixture.json")
	if err != nil {
		t.Fatal(err)
	}
	var f map[string]string
	if json.Unmarshal(raw, &f) != nil {
		t.Fatal("fixture invalid")
	}
	// Fixture subjects and references belong only to this disposable authority.
	f["submission"] = strings.ReplaceAll(f["submission"], "'upstreamName','list_tables','description'", "'annotations',jsonb_build_object('readOnlyHint',true),'outputSchema',jsonb_build_object('type','integer','maximum',9223372036854775807),'upstreamName','list_tables','description'")
	f["submission"] = strings.ReplaceAll(f["submission"], "'type','array'", "'type','array','maxItems',9007199254740993")
	mustSQL(t, admin, fmt.Sprintf("select * from bifurcate_api.submit_mcp_server_revision('org_one','%s',%s)", f["REQUESTOR"], f["submission"]))
	mustSQL(t, admin, fmt.Sprintf("select * from bifurcate_api.request_mcp_catalog_registration('%s','org_one','%s','%s','%s','create-catalog','%s','oauthcl_abcdefghijklmnop')", f["REGISTRATION"], f["SERVER"], f["REVISION"], f["REQUESTOR"], f["DIGEST"]))
	for _, transition := range [][3]string{{"requested", "validated", f["REQUESTOR"]}, {"validated", "approved", f["REVIEWER"]}, {"approved", "published", f["REVIEWER"]}} {
		mustSQL(t, admin, `select * from bifurcate_api.transition_mcp_catalog_registration($1,$2,$3,$4,null)`, f["REGISTRATION"], transition[0], transition[1], transition[2])
	}
	mustSQL(t, admin, `select * from bifurcate_api.activate_mcp_catalog_revision($1,$2)`, f["REGISTRATION"], f["REVIEWER"])
	reader := Reader{DB: db}
	ctx := context.Background()
	first, err := reader.Snapshot(ctx, "org_one")
	if err != nil || len(first.Backends) != 1 {
		t.Fatalf("published snapshot: %v", err)
	}
	tools := first.Backends[0].Definition["tools"].([]any)
	tool := tools[0].(map[string]any)
	if tool["annotations"].(map[string]any)["readOnlyHint"] != true || tool["outputSchema"].(map[string]any)["maximum"] != json.Number("9223372036854775807") {
		t.Fatal("full MCP descriptor lost")
	}
	schema := tool["inputSchema"].(map[string]any)
	if schema["properties"].(map[string]any)["schemas"].(map[string]any)["maxItems"] != json.Number("9007199254740993") {
		t.Fatal("sealed schema number rounded")
	}
	if tool["name"] != "supabase_list_tables" || tool["upstreamName"] != "list_tables" || first.Backends[0].Revision != f["REVISION"] || first.Backends[0].ActivationSequence != 1 {
		t.Fatal("descriptor or revision lost")
	}
	other, err := reader.Snapshot(ctx, "org_other")
	if err != nil || len(other.Backends) != 0 || other.Revision == first.Revision {
		t.Fatal("audience isolation failed")
	}
	repeat, err := reader.Snapshot(ctx, "org_one")
	if err != nil || repeat.Revision != first.Revision {
		t.Fatal("unstable snapshot hash")
	}
	if _, err = db.Exec(`delete from bifurcate.mcp_servers`); err == nil {
		t.Fatal("reader has publication privileges")
	}
	if _, err = db.Exec(`select * from bifurcate_api.claim_mcp_catalog_projection_events(1)`); err == nil {
		t.Fatal("reader can claim shared outbox")
	}
	org := "org_one"
	auth := authFunc(func(_ context.Context, token string) (eighti.Principal, error) {
		if token != "fixture" {
			return eighti.Principal{}, errors.New("denied")
		}
		return eighti.Principal{Subject: "fixture-subject", Organization: org, Role: "admin"}, nil
	})
	h := Handler(reader, auth)
	request := func(token, selected string) *httptest.ResponseRecorder {
		r := httptest.NewRequest("GET", "/internal/mcp/catalog", nil)
		if token != "" {
			r.Header.Set("Authorization", "Bearer "+token)
		}
		r.Header.Set("X-RE8CH-Tenant", selected)
		w := httptest.NewRecorder()
		h.ServeHTTP(w, r)
		return w
	}
	if request("", "").Code != 401 || request("forged", "").Code != 401 || request("fixture", "org_other").Code != 403 {
		t.Fatal("identity boundary failed")
	}
	w := request("fixture", "")
	if w.Code != 200 || w.Header().Get("Cache-Control") != "no-store" || w.Header().Get("ETag") != `"`+first.Revision+`"` {
		t.Fatal("authenticated snapshot unavailable")
	}
	org = "org_other"
	w = request("fixture", "")
	if w.Code != 200 || strings.Contains(w.Body.String(), "supabase_list_tables") {
		t.Fatal("active organization cached")
	}
	org = "org_one"
	mustSQL(t, admin, `select * from bifurcate_api.transition_mcp_catalog_registration($1,'published','revoked',$2,'test revoke')`, f["REGISTRATION"], f["REVIEWER"])
	revoked, err := reader.Snapshot(ctx, "org_one")
	if err != nil || len(revoked.Backends) != 0 || revoked.Revision == first.Revision {
		t.Fatal("revocation not reflected")
	}
	mustSQL(t, admin, `revoke select on bifurcate.active_mcp_catalog from adapter_read`)
	if request("fixture", "").Code != 503 {
		t.Fatal("unavailable authority did not fail closed")
	}
}
