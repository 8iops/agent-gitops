package eighti

import (
	"bytes"
	"context"
	"crypto"
	"crypto/rand"
	"crypto/rsa"
	"database/sql"
	"encoding/json"
	"net/http"
	"net/http/httptest"
	"os"
	"testing"
	"time"

	"github.com/coreos/go-oidc/v3/oidc"
	jose "github.com/go-jose/go-jose/v4"
	"github.com/go-jose/go-jose/v4/jwt"
)

func TestMetaHotReload(t *testing.T) {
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
	tenant := randomID("org")
	_, err = db.Exec(`INSERT INTO eighti.meta_instances VALUES ($1,'product','product-subject',$1,'registry')`, tenant)
	if err != nil {
		t.Fatal(err)
	}
	_, err = db.Exec(`INSERT INTO eighti.meta_objects(tenant,instance_ref,kind,ref,definition) VALUES ($1,'product','instance','product','{}')`, tenant)
	if err != nil {
		t.Fatal(err)
	}
	rt, err := Open(context.Background(), dsn)
	if err != nil {
		t.Fatal(err)
	}
	defer rt.Close()

	type M = map[string]any
	key, err := rsa.GenerateKey(rand.Reader, 2048)
	if err != nil {
		t.Fatal(err)
	}
	signer, err := jose.NewSigner(jose.SigningKey{Algorithm: jose.RS256, Key: key}, nil)
	if err != nil {
		t.Fatal(err)
	}
	const reader = "a1234567-0000-4123-8000-000000000001"
	tokens := map[string]string{}
	for _, subject := range []string{"admin", reader, "other", "product-subject"} {
		raw, _ := json.Marshal(M{"iss": "https://id.test", "aud": "eighti", "sub": subject, "exp": time.Now().Add(time.Minute).Unix()})
		msg, e := signer.Sign(raw)
		if e != nil {
			t.Fatal(e)
		}
		tokens[subject], err = msg.CompactSerialize()
		if err != nil {
			t.Fatal(err)
		}
	}
	identity := httptest.NewTLSServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		role := "operator"
		if r.Header.Get("Authorization") == "Bearer "+tokens["admin"] || r.Header.Get("Authorization") == "Bearer "+tokens["product-subject"] {
			role = "admin"
		}
		json.NewEncoder(w).Encode([]M{{"tenant_ref": tenant, "tenant_role": role, "is_active": true}})
	}))
	defer identity.Close()
	auth := &OIDC{verifier: oidc.NewVerifier("https://id.test", &oidc.StaticKeySet{PublicKeys: []crypto.PublicKey{&key.PublicKey}}, &oidc.Config{ClientID: "eighti"}), resolver: identity.URL, client: identity.Client(), IdentityRPC: true}
	pins := directoryAuthority{Issuer: "https://issuer.test", Audience: "https://eighti.test", Tenant: tenant, Owner: "8iops", Binding: "toolbind_0123456789abcdef0123456789abcdef", MetaBinding: "toolbind_1123456789abcdef0123456789abcdef", JWKS: jose.JSONWebKeySet{Keys: []jose.JSONWebKey{{Key: &key.PublicKey, KeyID: "meta"}}}}
	config, _ := json.Marshal(pins)
	handler, err := rt.WithDirectoryInvocation(rt.Handler(auth), string(config))
	if err != nil {
		t.Fatal(err)
	}
	api := httptest.NewServer(handler)
	defer api.Close()
	call := func(actor, path string, body M, status int) M {
		t.Helper()
		b, _ := json.Marshal(body)
		method := "POST"
		if body == nil {
			method = "GET"
		}
		req, _ := http.NewRequest(method, api.URL+"/v1/"+path, bytes.NewReader(b))
		req.Header.Set("Authorization", "Bearer "+tokens[actor])
		req.Header.Set("Content-Type", "application/json")
		res, e := api.Client().Do(req)
		if e != nil {
			t.Fatal(e)
		}
		defer res.Body.Close()
		var data M
		if e = json.NewDecoder(res.Body).Decode(&data); e != nil || res.StatusCode != status {
			t.Fatalf("%s %s %d want %d %v", actor, path, res.StatusCode, status, data["error"])
		}
		out, _ := data["result"].(M)
		t.Log(actor, path, body["phase"], res.StatusCode, data["error"])
		return out
	}
	const path = "meta/operations"
	instance := M{"kind": "instance", "ref": "product"}
	agent := M{"kind": "agent", "ref": "reader-one"}
	describe := func(actor string, target any, status int) M {
		return call(actor, path, M{"phase": "describe", "target": target}, status)
	}
	describe("admin", instance, 404)
	tools := []M{}
	for _, n := range []string{"agent.register", "definition.update", "access.grant", "access.revoke"} {
		tools = append(tools, M{"name": n, "upstreamName": n, "inputSchema": M{"type": "object"}})
	}
	rev := call("admin", "catalog/revisions", M{"serverRef": "registry", "definition": M{"class": "integration.mcp.meta", "endpoint": "https://service.test/mcp", "protocol": "streamable-http", "bindingRef": "product", "authMode": "binding-reference"}, "tools": tools}, 200)["revisionRef"]
	call("admin", "catalog/audiences", M{"serverRef": "registry", "revisionRef": rev, "expectedSequence": 0, "audiences": []string{tenant}}, 200)
	call("admin", "catalog/activate", M{"serverRef": "registry", "revisionRef": rev, "expectedSequence": 1}, 200)
	op := func(n string) M { return M{"serverRef": "registry", "revisionRef": rev, "toolName": n} }
	plan := func(actor string, target any, n string, args M, status int) M {
		return call(actor, path, M{"phase": "plan", "target": target, "expectedRevision": describe(actor, target, 200)["revision"], "operation": op(n), "arguments": args}, status)
	}
	apply := func(actor string, preview M, k string, status int) M {
		return call(actor, path, M{"phase": "apply", "planHash": preview["planHash"], "idempotencyKey": k}, status)
	}
	rename := plan("product-subject", "self", "definition.update", M{"displayName": "Managed instance"}, 200)
	apply("product-subject", rename, "service-rename", 200)
	if describe("admin", instance, 200)["definition"].(M)["displayName"] != "Managed instance" {
		t.Fatal("service update not observed")
	}
	call(reader, "sessions", M{"displayName": "Initial", "activityCategory": "testing"}, 200)
	reg := plan("admin", instance, "agent.register", M{"runtimeRef": "reader-one", "accountRef": reader, "definition": M{"displayName": "Initial"}}, 200)
	apply("admin", reg, "register-1", 200)
	describe("other", agent, 403)
	// Switch the same account to a Catalog-issued delegation for the remaining grant lifecycle.
	delegated, err := jose.NewSigner(jose.SigningKey{Algorithm: jose.RS256, Key: key}, (&jose.SignerOptions{}).WithHeader("kid", "meta"))
	if err != nil {
		t.Fatal(err)
	}
	now := time.Now().Unix()
	tokens[reader], err = jwt.Signed(delegated).Claims(M{"iss": pins.Issuer, "aud": pins.Audience, "sub": reader, "jti": "a1234567-0000-4123-8000-000000000002", "iat": now, "exp": now + 120, "active_org_ref": tenant, "owner_org_ref": pins.Owner, "binding_ref": pins.MetaBinding, "tool_ref": "tool://8iops/agent-meta", "scopes": []string{"agents.self.manage"}}).Serialize()
	if err != nil {
		t.Fatal(err)
	}
	describe(reader, instance, 403)
	update := M{"displayName": "Updated"}
	plan(reader, "self", "definition.update", update, 403)
	grant := plan("admin", instance, "access.grant", M{"grantee": agent, "resource": agent, "operation": op("definition.update"), "expiresAt": time.Now().UTC().Add(time.Hour)}, 200)
	apply("admin", grant, "grant-001", 200)
	plan(reader, "self", "definition.update", M{"role": "admin"}, 400)
	before := plan(reader, "self", "definition.update", update, 200)
	apply("other", before, "other-001", 409)
	apply(reader, before, "update-001", 200)
	apply(reader, before, "update-001", 200)
	apply(reader, before, "different-key", 409)
	if describe(reader, "self", 200)["definition"].(M)["displayName"] != "Updated" {
		t.Fatal("no live change")
	}
	stale := plan(reader, "self", "definition.update", M{"displayName": "Blocked"}, 200)
	listing := call("other", "agents", nil, 200)["agents"].([]any)
	if len(listing) != 1 || listing[0].(M)["displayName"] != "Updated" {
		t.Fatal("peer directory did not reload")
	}
	grantRef := grant["changes"].([]any)[0].(M)["resource"]
	revoke := plan("admin", grantRef, "access.revoke", M{}, 200)
	apply("admin", revoke, "revoke-01", 200)
	apply("admin", revoke, "revoke-01", 200)
	apply(reader, stale, "update-002", 403)
	if describe(reader, "self", 200)["definition"].(M)["displayName"] != "Updated" {
		t.Fatal("revoked mutation applied")
	}
	standing := M{"grantee": agent, "resource": agent, "operation": op("definition.update"), "lifetime": "untilRevoked"}
	standing["expiresAt"] = time.Now().UTC().Add(time.Hour)
	plan("admin", instance, "access.grant", standing, 400)
	delete(standing, "expiresAt")
	issue := func(key string) any {
		preview := plan("admin", instance, "access.grant", standing, 200)
		apply("admin", preview, key, 200)
		return preview["changes"].([]any)[0].(M)["resource"]
	}
	first := issue("standing-01")
	if _, err := db.Exec("DELETE FROM eighti.agent_sessions WHERE tenant=$1", tenant); err != nil {
		t.Fatal(err)
	}
	restore := plan("reader", "self", "definition.update", M{"displayName": "Restored"}, 200)
	apply("reader", restore, "restore-01", 200)
	blocked := plan("reader", "self", "definition.update", update, 200)
	apply("admin", plan("admin", first, "access.revoke", M{}, 200), "withdraw-01", 200)
	apply("reader", blocked, "blocked-01", 403)
	issue("standing-02")
	apply("reader", blocked, "blocked-01", 409)
	pending := plan("admin", instance, "definition.update", M{"displayName": "Stale"}, 200)
	call("admin", "catalog/revoke", M{"serverRef": "registry", "revisionRef": rev, "expectedSequence": 2}, 200)
	apply("admin", pending, "stale-001", 404)
}
