package main

import (
	"crypto/rand"
	"crypto/rsa"
	"encoding/json"
	"github.com/go-jose/go-jose/v4"
	"github.com/go-jose/go-jose/v4/jwt"
	"net/http"
	"net/http/httptest"
	"strings"
	"testing"
	"time"
)

func TestCatalogDelegation(t *testing.T) {
	key, err := rsa.GenerateKey(rand.Reader, 2048)
	if err != nil {
		t.Fatal(err)
	}
	const issuer = "https://issuer.example/invocation"
	const binding = "toolbind_0123456789abcdef0123456789abcdef"
	const tool = "tool://re8ch/merchant-b"
	pins, err := json.Marshal(map[string]any{"Issuer": issuer, "Binding": binding, "Tool": tool, "JWKS": jose.JSONWebKeySet{Keys: []jose.JSONWebKey{{Key: &key.PublicKey, KeyID: "current"}}}})
	if err != nil {
		t.Fatal(err)
	}
	c := config{"B", "a1234567-0000-4123-8000-000000000001", "https://merchant-b.service.re8ch.com", "https://identity.example", "re8ch", string(pins)}
	h, err := c.handler(verifier{}, &http.Client{Transport: stub{}})
	if err != nil {
		t.Fatal(err)
	}
	signer, err := jose.NewSigner(jose.SigningKey{Algorithm: jose.RS256, Key: key}, (&jose.SignerOptions{}).WithHeader("kid", "current"))
	if err != nil {
		t.Fatal(err)
	}
	now := time.Now().Unix()
	claims := map[string]any{"iss": issuer, "aud": c.origin, "sub": c.subject, "jti": "a1234567-0000-4123-8000-000000000002", "iat": now, "exp": now + 120, "active_org_ref": "re8ch", "owner_org_ref": "re8ch", "binding_ref": binding, "tool_ref": tool, "scopes": []string{"merchant.b.open"}}
	check := func(action, body string, want int) {
		t.Helper()
		raw, err := jwt.Signed(signer).Claims(claims).Serialize()
		if err != nil {
			t.Fatal(err)
		}
		req := httptest.NewRequest("POST", c.origin+"/v1/"+action, strings.NewReader(body))
		req.Header.Set("Content-Type", "application/json")
		req.Header.Set("Authorization", "Bearer "+raw)
		w := httptest.NewRecorder()
		h.ServeHTTP(w, req)
		if w.Code != want {
			t.Fatalf("got %d expected %d", w.Code, want)
		}
	}
	check("open", "{}", 200)
	check("home", "{}", 403)
	check("open", `{"workspace":"A"}`, 400)
	check("open?tenant=admin", "{}", 400)
	for field, value := range map[string]any{"active_org_ref": "admin", "owner_org_ref": "admin", "binding_ref": "wrong", "sub": "a1234567-0000-4123-8000-000000000003", "tool_ref": "tool://re8ch/merchant-a", "scopes": []string{"merchant.b.open", "merchant.a.open"}, "aud": "https://merchant-a.service.re8ch.com", "exp": now - 2} {
		old := claims[field]
		claims[field] = value
		check("open", "{}", 403)
		claims[field] = old
	}
}

type stub struct{}

func (stub) RoundTrip(*http.Request) (*http.Response, error) {
	w := httptest.NewRecorder()
	w.Write([]byte(`{"opened":"mms.pinduoduo.com"}`))
	return w.Result(), nil
}
