package eighti

import (
	"context"
	"crypto/rand"
	"crypto/rsa"
	"database/sql"
	"encoding/json"
	"github.com/go-jose/go-jose/v4"
	"github.com/go-jose/go-jose/v4/jwt"
	"net/http"
	"net/http/httptest"
	"os"
	"testing"
	"time"
)

func TestDelegatedUsagePostgres(t *testing.T) {
	dsn, admin := os.Getenv("EIGHTI_TEST_DATABASE_URL"), os.Getenv("EIGHTI_TEST_ADMIN_DATABASE_URL")
	if dsn == "" || admin == "" {
		t.Skip("isolated PostgreSQL required")
	}
	db, e := sql.Open("pgx", admin)
	if e != nil {
		t.Fatal(e)
	}
	defer db.Close()
	var n string
	if db.QueryRow("select current_database()").Scan(&n) != nil || n != "eighti_test" {
		t.Fatal("disposable database required")
	}
	rt, e := Open(context.Background(), dsn)
	if e != nil {
		t.Fatal(e)
	}
	defer rt.Close()
	key, err := rsa.GenerateKey(rand.Reader, 2048)
	if err != nil {
		t.Fatal(err)
	}
	a := directoryAuthority{Issuer: "https://issuer.test", Audience: "https://eighti.test", Owner: "8iops", Tenant: randomID("org"), Binding: "toolbind_0123456789abcdef0123456789abcdef", CatalogBinding: "toolbind_1123456789abcdef0123456789abcdef", JWKS: jose.JSONWebKeySet{Keys: []jose.JSONWebKey{{Key: &key.PublicKey, KeyID: "test"}}}}
	signer, e := jose.NewSigner(jose.SigningKey{Algorithm: jose.RS256, Key: key}, (&jose.SignerOptions{}).WithHeader("kid", "test"))
	if e != nil {
		t.Fatal(e)
	}
	cfg, _ := json.Marshal(a)
	h, e := rt.WithDirectoryInvocation(http.NotFoundHandler(), string(cfg))
	if e != nil {
		t.Fatal(e)
	}
	run := func(q string, args ...any) {
		t.Helper()
		if _, e := db.Exec(q, args...); e != nil {
			t.Fatal(e)
		}
	}
	run("CREATE TABLE eighti.test_live AS SELECT * FROM eighti.active_read_grants WITH NO DATA")
	run("ALTER TABLE eighti.test_live OWNER TO eighti_migrator")
	run("CREATE OR REPLACE VIEW eighti.active_read_grants AS SELECT * FROM eighti.test_live")
	defer run("DROP TABLE eighti.test_live")
	defer run("CREATE OR REPLACE VIEW eighti.active_read_grants AS SELECT NULL::text tenant,NULL::text owner_org,NULL::text binding_ref,NULL::text tool_ref,NULL::text audience,NULL::text scope,NULL::text revision_ref WHERE false")
	for i, c := range []struct{ path, tool, scope, binding string }{
		{"/v1/agents", "tool://8iops/agent-directory", "agents.read", a.Binding},
		{"/v1/catalog", "tool://8iops/tool-catalog", "catalog.read", a.CatalogBinding},
	} {
		id := "a1234567-0000-4123-8000-000000000002"
		if i == 1 {
			id = "a1234567-0000-4123-8000-000000000003"
		}
		now := time.Now().Unix()
		sign := func(id string) string {
			tok, e := jwt.Signed(signer).Claims(map[string]any{"iss": a.Issuer, "aud": a.Audience, "sub": "a1234567-0000-4123-8000-000000000001", "jti": id, "iat": now, "exp": now + 120, "active_org_ref": a.Tenant, "owner_org_ref": a.Owner, "binding_ref": c.binding, "tool_ref": c.tool, "scopes": []string{c.scope}}).Serialize()
			if e != nil {
				t.Fatal(e)
			}
			return tok
		}
		call := func(tok string, want int) {
			t.Helper()
			req := httptest.NewRequest("GET", c.path, nil)
			req.Header.Set("Authorization", "Bearer "+tok)
			w := httptest.NewRecorder()
			h.ServeHTTP(w, req)
			if w.Code != want {
				t.Fatal(c.path, w.Code, w.Body.String())
			}
		}
		tok := sign(id)
		call(tok, 403)
		run("insert into eighti.test_live values ($1,$2,$3,$4,$5,$6,'rev1')", a.Tenant, a.Owner, c.binding, c.tool, a.Audience, c.scope)
		call(tok, 200)
		call(tok, 403)
		run("delete from eighti.test_live")
		call(sign("a1234567-0000-4123-8000-000000000004"), 403)
		var total int
		if err := db.QueryRow("select count(*) from eighti.delegated_read_usage where tenant=$1 and binding_ref=$2 and quantity=1", a.Tenant, c.binding).Scan(&total); err != nil || total != 1 {
			t.Fatal(total, err)
		}
		original := a.Tenant
		if _, err := rt.ShadowReads(string(cfg)); err == nil {
			t.Fatal("cross-org shadow enabled")
		}
		a.Tenant = a.Owner
		pins, _ := json.Marshal(a)
		shadow, err := rt.ShadowReads(string(pins))
		if err != nil {
			t.Fatal(err)
		}
		ctx := context.Background()
		actor := Principal{Subject: "a1234567-0000-4123-8000-000000000001", Role: "viewer", Organization: a.Owner}
		run("insert into eighti.test_live values ($1,$2,$3,$4,$5,$6,'rev1')", a.Tenant, a.Owner, c.binding, c.tool, a.Audience, c.scope)
		grants, err := shadow.Grants(ctx, actor)
		if err != nil || len(grants) != 1 || grants[0].Tool != c.tool {
			t.Fatal(grants, err)
		}
		other := actor
		other.Subject = "someone-else"
		token := sign("b" + id[1:])
		if _, err := shadow.Read(ctx, other, grants[0], token); err == nil {
			t.Fatal("borrowed identity")
		}
		if _, err := shadow.Read(ctx, actor, grants[0], token); err != nil {
			t.Fatal(c.path, err)
		}
		if _, err := shadow.Read(ctx, actor, grants[0], token); err == nil {
			t.Fatal("replayed delegation")
		}
		run("delete from eighti.test_live")
		if _, err := shadow.Read(ctx, actor, grants[0], sign("c"+id[1:])); err == nil {
			t.Fatal("read after revocation")
		}
		if grants, err := shadow.Grants(ctx, actor); err != nil || len(grants) != 0 {
			t.Fatal("stale tool list")
		}
		a.Tenant = original

	}
}
