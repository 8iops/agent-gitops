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
	"strings"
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
	t.Run("independent consumer grants", func(t *testing.T) {
		a.Tenant = a.Owner
		a.MetaBinding = "toolbind_2123456789abcdef0123456789abcdef"
		alice, bob := randomID("buyer"), randomID("buyer")
		agents, catalog := "toolbind_a123456789abcdef0123456789abcdef", "toolbind_b123456789abcdef0123456789abcdef"
		a.Consumers = []readConsumer{{Tenant: alice, Binding: agents}, {Tenant: bob, CatalogBinding: catalog}}
		raw, _ := json.Marshal(a)
		shadow, err := rt.ShadowReads(string(raw))
		if err != nil {
			t.Fatal(err)
		}
		const subject = "a1234567-0000-4123-8000-000000000001"
		actor := func(org string) Principal { return Principal{Subject: subject, Role: "viewer", Organization: org} }
		ctx := context.Background()
		sign := func(org, owner, binding, tool, scope, id string) string {
			t.Helper()
			now := time.Now().Unix()
			token, err := jwt.Signed(signer).Claims(map[string]any{"iss": a.Issuer, "aud": a.Audience, "sub": subject, "jti": id, "iat": now, "exp": now + 120, "active_org_ref": org, "owner_org_ref": owner, "binding_ref": binding, "tool_ref": tool, "scopes": []string{scope}}).Serialize()
			if err != nil {
				t.Fatal(err)
			}
			return token
		}
		run("insert into eighti.agent_sessions(session_ref,tenant,subject,display_name,activity_category,expires_at) values ($1,$2,$3,'visible-buyer','research',now()+interval '5 min'),($4,$5,$3,'hidden-buyer','research',now()+interval '5 min')", randomID("session"), alice, subject, randomID("session"), bob)
		for i, tc := range []struct{ org, other, binding, tool, scope, path, id string }{
			{alice, bob, agents, "tool://8iops/agent-directory", "agents.read", "/v1/agents", "d1234567-0000-4123-8000-000000000001"},
			{bob, alice, catalog, "tool://8iops/tool-catalog", "catalog.read", "/v1/catalog", "d1234567-0000-4123-8000-000000000002"},
		} {
			call := func(token string, status int, tenants ...string) {
				t.Helper()
				req := httptest.NewRequest("GET", tc.path, nil)
				req.Header.Set("Authorization", "Bearer "+token)
				for _, tenant := range tenants {
					req.Header.Add("X-RE8CH-Tenant", tenant)
				}
				w := httptest.NewRecorder()
				shadow.provider.ServeHTTP(w, req)
				if w.Code != status {
					t.Fatalf("%s got %d want %d %s", tc.path, w.Code, status, w.Body.String())
				}
			}
			token := sign(tc.org, a.Owner, tc.binding, tc.tool, tc.scope, tc.id)
			call(token, 403)
			add := func(tenant, rev string) {
				run("insert into eighti.test_live values ($1,$2,$3,$4,$5,$6,$7)", tenant, a.Owner, tc.binding, tc.tool, a.Audience, tc.scope, rev)
			}
			add(tc.other, "wrong")
			call(token, 403)
			call(sign(tc.other, a.Owner, tc.binding, tc.tool, tc.scope, tc.id), 401)
			add(tc.org, "consumer-rev")
			call(token, 403, tc.other)
			call(token, 403, tc.org, tc.org)
			call(sign(tc.org, tc.org, tc.binding, tc.tool, tc.scope, tc.id), 401)
			call(sign(tc.org, a.Owner, a.Binding, tc.tool, tc.scope, tc.id), 401)
			call(sign(tc.org, a.Owner, tc.binding, tc.tool, "agents.self.manage", tc.id), 401)
			call(token+"x", 401)
			if _, err := (metaAuthority{a}).Authenticate(ctx, sign(tc.org, a.Owner, a.MetaBinding, "tool://8iops/agent-meta", "agents.self.manage", tc.id)); err == nil {
				t.Fatal("consumer meta access")
			}
			if grants, err := shadow.Grants(ctx, actor(tc.other)); err != nil || len(grants) != 0 {
				t.Fatal("binding borrowed by another tenant")
			}
			grants, err := shadow.Grants(ctx, actor(tc.org))
			if err != nil || len(grants) != 1 {
				t.Fatal(grants, err)
			}
			g := grants[0]
			if _, err := shadow.Read(ctx, actor(tc.other), g, token); err == nil {
				t.Fatal("cross-tenant read")
			}
			add(tc.org, "ambiguous")
			call(token, 403)
			if _, err := shadow.Grants(ctx, actor(tc.org)); err == nil {
				t.Fatal("ambiguous grant")
			}
			run("delete from eighti.test_live where revision_ref='ambiguous'")
			body, err := shadow.Read(ctx, actor(tc.org), g, token)
			if err != nil || !strings.Contains(body, tc.org) || strings.Contains(body, tc.other) || strings.Contains(body, "hidden-buyer") || i == 0 && !strings.Contains(body, "visible-buyer") {
				t.Fatalf("unexpected consumer data %s %v", body, err)
			}
			call(token, 403)
			run("delete from eighti.test_live")
			call(sign(tc.org, a.Owner, tc.binding, tc.tool, tc.scope, "e"+tc.id[1:]), 403)
			var count int
			if err := db.QueryRow("select count(*) from eighti.delegated_read_usage where tenant=$1 and owner_org=$2 and binding_ref=$3 and revision_ref='consumer-rev' and quantity=1", tc.org, a.Owner, tc.binding).Scan(&count); err != nil || count != 1 {
				t.Fatal(count, err)
			}
		}
	})
}
