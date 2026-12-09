package eighti

import (
	"context"
	"crypto"
	"crypto/rand"
	"crypto/rsa"
	"encoding/json"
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
