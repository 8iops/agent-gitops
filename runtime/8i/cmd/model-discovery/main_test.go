package main

import (
	"crypto/rand"
	"crypto/rsa"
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

func TestDiscovery(t *testing.T) {
	key, err := rsa.GenerateKey(rand.Reader, 2048)
	if err != nil {
		t.Fatal(err)
	}
	signer, err := jose.NewSigner(jose.SigningKey{Algorithm: jose.RS256, Key: key}, (&jose.SignerOptions{}).WithHeader("kid", "test"))
	if err != nil {
		t.Fatal(err)
	}
	secret := "sk-" + strings.Repeat("x", 20)
	gateway := httptest.NewTLSServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		if r.URL.RequestURI() != "/v1/models" || r.Header.Get("Authorization") != "" || r.Header.Get("x-litellm-api-key") != secret || r.Header.Get("Cookie") != "" {
			t.Error("upstream credential boundary")
		}
		_, _ = w.Write([]byte(`{"data":[{"id":"one","owner":"hidden"},{"id":"two"}]}`))
	}))
	defer gateway.Close()
	now := time.Now()
	p := policy{"issuer", "https://demo.service.example", "consumer", "provider", "binding", gateway.URL, jose.JSONWebKey{Key: &key.PublicKey, KeyID: "test"}, []grant{{"subject", secret, []string{"one", "absent"}, now.Add(time.Hour)}}}
	v := invocation{jwt.Claims{Subject: "subject", Audience: jwt.Audience{p.Audience}, Issuer: p.Issuer, Expiry: jwt.NewNumericDate(now.Add(time.Minute)), ID: "receipt"}, p.Tenant, p.Owner, "tool://litellm/models", p.Binding, []string{"litellm.models.read"}}
	file := t.TempDir() + "/grants.json"
	call := func(v invocation, path string, want int) {
		b, e := json.Marshal(p)
		if e != nil || os.WriteFile(file, b, 0600) != nil {
			t.Fatal("fixture")
		}
		token, e := jwt.Signed(signer).Claims(v).Serialize()
		if e != nil {
			t.Fatal(e)
		}
		r := httptest.NewRequest("GET", path, nil)
		r.Header.Set("Authorization", "Bearer "+token)
		r.Header.Set("Cookie", "session=private")
		w := httptest.NewRecorder()
		endpoint{file, gateway.Client()}.ServeHTTP(w, r)
		if w.Code != want {
			t.Fatalf("got %d want %d", w.Code, want)
		}
		if want == 200 && w.Body.String() != `{"data":[{"id":"one"}],"object":"list"}`+"\n" {
			t.Fatal("unexpected projection")
		}
	}
	call(v, "/v1/models", 200)
	call(v, "/v1/models?scope=all", 400)
	for _, change := range []func(*invocation){
		func(a *invocation) { a.Subject = "other" }, func(a *invocation) { a.Owner = "other" }, func(a *invocation) { a.Tenant = "other" },
		func(a *invocation) { a.Binding = "other" }, func(a *invocation) { a.Audience = jwt.Audience{"other"} },
		func(a *invocation) { a.Scopes = []string{"litellm.models.read", "write"} }, func(a *invocation) { a.Tool = "tool://other/models" },
		func(a *invocation) { a.Expiry = jwt.NewNumericDate(now.Add(-time.Minute)) }, func(a *invocation) { a.Expiry = jwt.NewNumericDate(now.Add(time.Hour)) },
	} {
		bad := v
		change(&bad)
		call(bad, "/v1/models", 403)
	}
	p.Callers[0].Until = now
	call(v, "/v1/models", 403)
	p.Callers = nil
	call(v, "/v1/models", 403)
}
