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
	a.MetaBinding = "toolbind_1123456789abcdef0123456789abcdef"
	ma := metaAuthority{a}
	if _, err := ma.Authenticate(ctx, token); err == nil {
		t.Fatal("directory token accepted as meta")
	}
	claims["tool_ref"] = "tool://8iops/agent-meta"
	claims["scopes"] = []string{"agents.self.manage"}
	if _, err := ma.Authenticate(ctx, sign()); err == nil {
		t.Fatal("directory binding accepted as meta")
	}
	claims["binding_ref"] = a.MetaBinding
	mt := sign()
	mp, err := ma.Authenticate(ctx, mt)
	if err != nil || mp != p {
		t.Fatal("delegation changed principal", err)
	}
	if _, err := a.Authenticate(ctx, mt); err == nil {
		t.Fatal("meta accepted as directory")
	}
	cfg, _ := json.Marshal(a)
	both, err := r.WithDirectoryInvocation(native, string(cfg))
	if err != nil {
		t.Fatal(err)
	}
	for _, tc := range []struct {
		path, bearer string
		want         int
	}{
		{"/v1/meta/operations", token, 401},
		{"/v1/meta/operations?override=1", mt, 403},
		{"/v1/sessions", mt, 403},
	} {
		req := httptest.NewRequest("POST", tc.path, nil)
		req.Header.Set("Authorization", "Bearer "+tc.bearer)
		w := httptest.NewRecorder()
		both.ServeHTTP(w, req)
		if w.Code != tc.want {
			t.Fatalf("%s: %d", tc.path, w.Code)
		}
	}
	handler := directoryDispatch(native, http.HandlerFunc(func(w http.ResponseWriter, _ *http.Request) { w.WriteHeader(204) }), nil, nil)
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

	a.CatalogBinding = "toolbind_2123456789abcdef0123456789abcdef"
	claims["tool_ref"] = "tool://8iops/tool-catalog"
	claims["scopes"] = []string{"catalog.read"}
	claims["binding_ref"] = a.CatalogBinding
	ct := sign()
	ca := catalogReadAuthority{a}
	if cp, err := ca.Authenticate(ctx, ct); err != nil || cp != p {
		t.Fatal(cp, err)
	}
	for _, bad := range []string{token, mt} {
		if _, err := ca.Authenticate(ctx, bad); err == nil {
			t.Fatal("other binding accepted")
		}
	}
	for k, v := range map[string]any{"binding_ref": a.Binding, "tool_ref": "tool://8iops/agent-directory", "scopes": []string{"agents.read"}, "active_org_ref": "other"} {
		prev := claims[k]
		claims[k] = v
		if _, err := ca.Authenticate(ctx, sign()); err == nil {
			t.Fatal(k)
		}
		claims[k] = prev
	}
	cfg, _ = json.Marshal(a)
	all, err := r.WithDirectoryInvocation(native, string(cfg))
	if err != nil {
		t.Fatal(err)
	}
	for _, tc := range []struct {
		h                    http.Handler
		method, path, bearer string
		want                 int
	}{
		{both, "GET", "/v1/catalog", ct, 403},
		{all, "GET", "/v1/agents", ct, 401},
		{all, "GET", "/v1/catalog", token, 401},
		{all, "GET", "/v1/catalog", mt, 401},
		{all, "POST", "/v1/catalog", ct, 403},
		{all, "GET", "/v1/catalog?tenant=x", ct, 403},
		{all, "GET", "/v1/catalog/publications", ct, 403},
		{all, "GET", "/v1/catalog", "native", 404},
	} {
		req := httptest.NewRequest(tc.method, tc.path, nil)
		req.Header.Set("Authorization", "Bearer "+tc.bearer)
		w := httptest.NewRecorder()
		tc.h.ServeHTTP(w, req)
		if w.Code != tc.want {
			t.Errorf("%s %s: %d", tc.method, tc.path, w.Code)
		}
	}
	probe := directoryDispatch(native, native, native, http.HandlerFunc(func(w http.ResponseWriter, req *http.Request) {
		got, err := ca.Authenticate(req.Context(), req.Header.Get("Authorization")[7:])
		if err != nil || got != p {
			t.Fatal("unexpected principal")
		}
		w.WriteHeader(200)
	}))
	req := httptest.NewRequest("GET", "/v1/catalog", nil)
	req.Header.Set("Authorization", "Bearer "+ct)
	w := httptest.NewRecorder()
	probe.ServeHTTP(w, req)
	if w.Code != 200 {
		t.Fatalf("catalog read %d", w.Code)
	}
	for _, bad := range []string{a.Binding, a.MetaBinding, "invalid"} {
		a.CatalogBinding = bad
		cfg, _ = json.Marshal(a)
		if _, err := r.WithDirectoryInvocation(native, string(cfg)); err == nil {
			t.Fatal("invalid binding")
		}
	}
}

func TestReadConsumerPins(t *testing.T) {
	const (
		agents  = "toolbind_a123456789abcdef0123456789abcdef"
		catalog = "toolbind_b123456789abcdef0123456789abcdef"
	)
	a := directoryAuthority{Owner: "8iops", Tenant: "8iops", Binding: "toolbind_0123456789abcdef0123456789abcdef", CatalogBinding: "toolbind_1123456789abcdef0123456789abcdef", MetaBinding: "toolbind_2123456789abcdef0123456789abcdef"}
	if _, ok := a.readPins("tenant-a"); ok {
		t.Fatal("extra tenant enabled by default")
	}
	for _, pins := range [][]readConsumer{
		{{"8iops", agents, ""}}, {{"admin", agents, ""}}, {{"*", agents, ""}}, {{"tenant-a", "", ""}},
		{{"tenant-a", "bad", ""}}, {{"tenant-a", agents, agents}}, {{"tenant-a", a.MetaBinding, ""}},
		{{"tenant-a", a.CatalogBinding, ""}}, {{"tenant-a", "", a.Binding}},
		{{"tenant-a", agents, ""}, {"tenant-a", "", catalog}},
		{{"tenant-a", agents, ""}, {"tenant-b", "", agents}},
	} {
		a.Consumers = pins
		if a.validConsumers() {
			t.Fatalf("ambiguous consumer pins: %+v", pins)
		}
	}
	a.Consumers = []readConsumer{{"tenant-a", agents, catalog}}
	if !a.validConsumers() {
		t.Fatal("distinct read pins rejected")
	}
	a.CatalogBinding = ""
	if a.validConsumers() {
		t.Fatal("enabled disabled catalog")
	}
}
