package eighti

import (
	"context"
	"crypto/rand"
	"crypto/rsa"
	"encoding/json"
	"net/http"
	"net/http/httptest"
	"testing"
	"time"

	"github.com/go-jose/go-jose/v4"
	"github.com/go-jose/go-jose/v4/jwt"
)

func TestDirectoryInvocation(t *testing.T) {
	key, err := rsa.GenerateKey(rand.Reader, 2048)
	if err != nil {
		t.Fatal(err)
	}
	a := directoryAuthority{Issuer: "https://issuer.example/invocation", Audience: "https://eighti.example", Owner: "8iops", Tenant: "re8ch", Binding: "toolbind_0123456789abcdef0123456789abcdef", JWKS: jose.JSONWebKeySet{Keys: []jose.JSONWebKey{{Key: &key.PublicKey, KeyID: "current"}}}}
	config, err := json.Marshal(a)
	if err != nil {
		t.Fatal(err)
	}
	r := new(Runtime)
	native := http.NotFoundHandler()
	if _, err := r.WithDirectoryInvocation(native, string(config)); err != nil {
		t.Fatal(err)
	}
	if _, err := r.WithDirectoryInvocation(native, "{}"); err == nil {
		t.Fatal("empty pins accepted")
	}
	signer, err := jose.NewSigner(jose.SigningKey{Algorithm: jose.RS256, Key: key}, (&jose.SignerOptions{}).WithHeader("kid", "current"))
	if err != nil {
		t.Fatal(err)
	}
	now := time.Now().Unix()
	claims := map[string]any{"iss": a.Issuer, "aud": a.Audience, "sub": "a1234567-0000-4123-8000-000000000001", "jti": "a1234567-0000-4123-8000-000000000002", "iat": now, "exp": now + 120, "active_org_ref": a.Tenant, "owner_org_ref": a.Owner, "binding_ref": a.Binding, "tool_ref": "tool://8iops/agent-directory", "scopes": []string{"agents.read"}}
	sign := func() string {
		raw, e := jwt.Signed(signer).Claims(claims).Serialize()
		if e != nil {
			t.Fatal(e)
		}
		return raw
	}
	token := sign()
	ctx := context.Background()
	p, err := a.Authenticate(ctx, token)
	if err != nil || p.Role != "viewer" || p.Subject != claims["sub"] || p.Organization != a.Tenant {
		t.Fatal(p, err)
	}
	for k, v := range map[string]any{"iss": "https://other.example", "aud": []string{a.Audience, "other"}, "sub": "invalid", "jti": nil, "iat": now - 301, "exp": now - 1, "active_org_ref": "other", "owner_org_ref": "other", "tool_ref": "other", "binding_ref": "other", "scopes": []string{"agents.read", "write"}} {
		prev := claims[k]
		claims[k] = v
		if _, err := a.Authenticate(ctx, sign()); err == nil {
			t.Errorf("accepted %s", k)
		}
		claims[k] = prev
	}
	if _, err := a.Authenticate(ctx, token+"x"); err == nil {
		t.Fatal("invalid signature")
	}
	handler := directoryDispatch(native, http.HandlerFunc(func(w http.ResponseWriter, _ *http.Request) { w.WriteHeader(204) }))
	for _, tc := range []struct {
		method, path, bearer string
		want                 int
	}{
		{"GET", "/v1/agents", token, 204}, {"HEAD", "/v1/agents", token, 403}, {"GET", "/v1/agents?tenant=other", token, 403}, {"POST", "/v1/agents", token, 403}, {"GET", "/mcp", token, 403}, {"GET", "/v1/agents", "opaque", 404},
	} {
		req := httptest.NewRequest(tc.method, tc.path, nil)
		req.Header.Set("Authorization", "Bearer "+tc.bearer)
		w := httptest.NewRecorder()
		handler.ServeHTTP(w, req)
		if w.Code != tc.want {
			t.Errorf("%s %s: %d", tc.method, tc.path, w.Code)
		}
	}
}
