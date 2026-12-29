package eighti

import (
	"context"
	"crypto"
	"crypto/rand"
	"crypto/rsa"
	"encoding/json"
	"errors"
	"github.com/coreos/go-oidc/v3/oidc"
	jose "github.com/go-jose/go-jose/v4"
	"net/http"
	"net/http/httptest"
	"testing"
	"time"
)

func TestSignedOIDCClaimsAndResolverBinding(t *testing.T) {
	key, e := rsa.GenerateKey(rand.Reader, 2048)
	if e != nil {
		t.Fatal(e)
	}
	resolverSubject := "alice"
	var rpc any
	api := httptest.NewTLSServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		if rpc != nil {
			json.NewEncoder(w).Encode(rpc)
			return
		}
		json.NewEncoder(w).Encode(Principal{resolverSubject, "customer", "operator"})
	}))
	defer api.Close()
	a := &OIDC{verifier: oidc.NewVerifier("https://identity.customer", &oidc.StaticKeySet{PublicKeys: []crypto.PublicKey{&key.PublicKey}}, &oidc.Config{ClientID: "eighti"}), resolver: api.URL, client: api.Client()}
	sign := func(issuer, aud, sub string, exp int64, signKey *rsa.PrivateKey) string {
		signer, e := jose.NewSigner(jose.SigningKey{Algorithm: jose.RS256, Key: signKey}, nil)
		if e != nil {
			t.Fatal(e)
		}
		payload, _ := json.Marshal(map[string]any{"iss": issuer, "aud": aud, "sub": sub, "exp": exp})
		obj, e := signer.Sign(payload)
		if e != nil {
			t.Fatal(e)
		}
		token, e := obj.CompactSerialize()
		if e != nil {
			t.Fatal(e)
		}
		return token
	}
	future := time.Now().Add(time.Minute).Unix()
	token := sign("https://identity.customer", "eighti", "alice", future, key)
	if p, e := a.Authenticate(context.Background(), token); e != nil || p.Subject != "alice" {
		t.Fatalf("valid identity: %v", e)
	}
	a.IdentityRPC = true
	rpc = []any{map[string]any{"tenant_ref": "customer", "tenant_role": "operator", "is_active": true}}
	if p, e := a.Authenticate(context.Background(), token); e != nil || p.Subject != "alice" || p.Organization != "customer" {
		t.Fatalf("canonical RPC %v %+v", e, p)
	}
	if _, err := a.Authenticate(WithMerchantWorkspace(context.Background()), token); err == nil {
		t.Fatal("missing merchant membership")
	}
	rpc = []any{map[string]any{"tenant_ref": "admin", "tenant_role": "admin", "is_active": true}, map[string]any{"tenant_ref": "re8ch", "tenant_role": "viewer", "is_active": false}}
	for _, tc := range []struct{ want, org, role string }{{"", "re8ch", "viewer"}, {"admin", "admin", "admin"}, {"re8ch", "re8ch", "viewer"}} {
		ctx := WithHiveWorkspace(context.Background(), tc.want)
		p, e := a.Authenticate(ctx, token)
		if e != nil || p.Organization != tc.org || p.Role != tc.role || len(ctx.Value(pageKey{}).(*pageScope).organizations) != 2 {
			t.Fatalf("workspace %+v %v", p, e)
		}
	}
	if _, e := a.Authenticate(WithHiveWorkspace(context.Background(), "foreign"), token); e == nil {
		t.Fatal("foreign workspace")
	}
	for _, tc := range []struct{ want, org string }{{"", "re8ch"}, {"admin", "admin"}, {"foreign", ""}} {
		ctx, scope := withConnectorWorkspace(context.Background(), tc.want)
		if p, e := a.Authenticate(ctx, token); p.Organization != tc.org || (e == nil) != (tc.org != "") || len(scope.organizations) != 2 {
			t.Fatalf("connector workspace %+v %v", p, e)
		}
	}
	merchant := WithMerchantWorkspace(context.Background())
	if p, err := a.Authenticate(merchant, token); err != nil || p.Organization != "re8ch" || p.Role != "viewer" || merchant.Value(pageKey{}) != nil {
		t.Fatal("must resolve actual merchant membership without global privileges")
	}
	resolver := a.resolver
	a.resolver = "https://127.0.0.1:1/unreachable"
	if _, e := a.Authenticate(context.Background(), token); !errors.Is(e, errAuthority) {
		t.Fatal("an outage looks like a bad sign-in", e)
	}
	a.resolver = resolver
	if p, e := a.Authenticate(context.Background(), token); e != nil || p.Organization != "admin" {
		t.Fatal("global context changed")
	}
	for _, bad := range []any{[]any{}, []any{map[string]any{"tenant_ref": "customer", "tenant_role": "superuser", "is_active": true}}, []any{map[string]any{"tenant_ref": "customer", "tenant_role": "operator", "is_active": false}}, []any{map[string]any{"tenant_ref": "customer", "tenant_role": "operator", "is_active": true}, map[string]any{"tenant_ref": "other", "tenant_role": "admin", "is_active": true}}} {
		rpc = bad
		if _, e := a.Authenticate(context.Background(), token); e == nil {
			t.Fatal("invalid canonical context accepted")
		}
	}
	rpc = nil
	a.IdentityRPC = false
	other, _ := rsa.GenerateKey(rand.Reader, 2048)
	for _, bad := range []string{sign("https://attacker", "eighti", "alice", future, key), sign("https://identity.customer", "other", "alice", future, key), sign("https://identity.customer", "eighti", "alice", time.Now().Add(-time.Hour).Unix(), key), sign("https://identity.customer", "eighti", "alice", future, other), "unsigned.jwt.claims"} {
		if _, e = a.Authenticate(context.Background(), bad); e == nil {
			t.Fatal("malicious identity accepted")
		}
	}
	resolverSubject = "mallory"
	if _, e = a.Authenticate(context.Background(), token); e == nil {
		t.Fatal("resolver subject substitution accepted")
	}
}
