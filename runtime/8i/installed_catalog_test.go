package eighti

import (
	"context"
	"crypto/rand"
	"crypto/rsa"
	"encoding/json"
	"github.com/go-jose/go-jose/v4"
	"github.com/go-jose/go-jose/v4/jwt"
	"net/http/httptest"
	"os"
	"path/filepath"
	"strings"
	"testing"
	"time"
)

func TestInstalledCatalogHotReload(t *testing.T) {
	dir := t.TempDir()
	file := filepath.Join(dir, "catalog.json")
	key, err := rsa.GenerateKey(rand.Reader, 2048)
	if err != nil {
		t.Fatal(err)
	}
	a := directoryAuthority{Issuer: "https://issuer.example", Owner: "8iops", Tenant: "re8ch", Audience: "https://eighti.example", Binding: "toolbind_" + strings.Repeat("a", 32), CatalogBinding: "toolbind_" + strings.Repeat("b", 32), JWKS: jose.JSONWebKeySet{Keys: []jose.JSONWebKey{{Key: &key.PublicKey, KeyID: "test"}}}}
	raw, _ := json.Marshal(a)
	r := new(Runtime)
	if err := r.ConfigureInstalledCatalog(file, string(raw)); err != nil {
		t.Fatal(err)
	}
	if len(r.installedEntries("re8ch")) != 0 {
		t.Fatal("tools before install")
	}
	payload, err := os.ReadFile("../../operations/catalog-directory/installed.json")
	if err != nil {
		t.Fatal(err)
	}
	replace := func(data []byte) {
		if e := os.WriteFile(file+".new", data, 0600); e != nil {
			t.Fatal(e)
		}
		if e := os.Rename(file+".new", file); e != nil {
			t.Fatal(e)
		}
	}
	replace(payload)
	entries := r.installedEntries("re8ch")
	if len(entries) != 2 || len(r.installedEntries("admin")) != 0 {
		t.Fatal("invalid install audience", len(entries))
	}
	e, err := r.installedCatalog("re8ch")
	if err != nil {
		t.Fatal(err)
	}
	one := e[0]
	p := Principal{Organization: "re8ch", Role: "viewer", Subject: "a1234567-0000-4123-8000-000000000001"}
	ref := "collaboration://" + strings.Repeat("a", 32)
	in := invocationRequest{Server: entries[0].ServerRef, Revision: entries[0].Revision, Tool: entries[0].ToolName, Arguments: map[string]any{"connectionRef": ref}}
	signer, err := jose.NewSigner(jose.SigningKey{Algorithm: jose.RS256, Key: key}, (&jose.SignerOptions{}).WithHeader("kid", "test"))
	if err != nil {
		t.Fatal(err)
	}
	now := time.Now().Unix()
	sign := func(changes map[string]any) string {
		c := map[string]any{"iss": a.Issuer, "sub": p.Subject, "iat": now, "exp": now + 60, "aud": one.Publication.Definition.Endpoint, "jti": "13560000-0000-4000-8000-000000000001", "tool_ref": one.Publication.Definition.Binding, "binding_ref": ref, "owner_org_ref": one.Owner, "active_org_ref": p.Organization, "scopes": one.Required[in.Tool]}
		for k, v := range changes {
			c[k] = v
		}
		token, err := jwt.Signed(signer).Claims(c).Serialize()
		if err != nil {
			t.Fatal(err)
		}
		return token
	}
	if !a.authorizeInstalled(sign(nil), p, one, in) {
		t.Fatal("valid proof rejected")
	}
	for k, v := range map[string]any{"sub": "a1234567-0000-4123-8000-000000000002", "exp": now - 1, "active_org_ref": "other", "aud": "https://elsewhere.example", "tool_ref": "tool://other/provider", "owner_org_ref": "other", "binding_ref": "collaboration://" + strings.Repeat("b", 32), "scopes": []string{"unrelated"}} {
		if a.authorizeInstalled(sign(map[string]any{k: v}), p, one, in) {
			t.Fatalf("accepted mismatched %s", k)
		}
	}
	req := httptest.NewRequest("POST", "/v1/catalog/invoke", nil)
	req.Header.Set("X-8i-Invocation", sign(nil))
	replace([]byte(strings.Replace(string(payload), `"sequence": 1`, `"sequence": 2`, 1)))
	if r.installedEntries("re8ch")[0].Revision == in.Revision {
		t.Fatal("stale revision")
	}
	if _, err := r.invokeInstalled(context.Background(), req, p, in); err == nil || err.(failure).status != 404 {
		t.Fatal("stale invocation admitted")
	}
	replace([]byte("[]"))
	if len(r.installedEntries("re8ch")) != 0 {
		t.Fatal("withdrawal failed")
	}
	replace([]byte("invalid"))
	if _, err := r.installedCatalog("re8ch"); err == nil {
		t.Fatal("bad projection")
	}
}
