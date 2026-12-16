package eighti

import (
	"context"
	"crypto/sha256"
	"encoding/base64"
	"fmt"
	"net/http"
	"net/http/httptest"
	"testing"
)

func TestInstallationAuthority(t *testing.T) {
	r := &Runtime{}
	user := authFunc(func(context.Context, string) (Principal, error) { return Principal{Subject: "human"}, nil })
	const issuer = "https://issuer.test"
	const claims = `{"iss":"https://issuer.test","aud":["urn:biziops:installation:identity:company:agent"]}`
	token := "header." + base64.RawURLEncoding.EncodeToString([]byte(claims)) + ".signature"
	subject := fmt.Sprintf("svc:%x", sha256.Sum256([]byte(`["https://issuer.test","company","agent","bound-uid"]`)))
	status := 200
	calls := 0
	server := httptest.NewTLSServer(http.HandlerFunc(func(w http.ResponseWriter, req *http.Request) {
		calls++
		if req.Header.Get("Authorization") != "Bearer "+token || req.Method != "POST" || req.URL.RequestURI() != "/internal/v1/installation/identity" {
			t.Error("unexpected request")
		}
		if status == 307 {
			http.Redirect(w, req, "/other", 307)
			return
		}
		w.WriteHeader(status)
		fmt.Fprintf(w, `{"issuer":"https://issuer.test","organization":"company","installation":"agent","accountUID":"bound-uid","serviceSubject":%q}`, subject)
	}))
	defer server.Close()
	a := InstallationAuthority{Endpoint: server.URL + "/internal/v1/installation/identity", Issuer: issuer, Organization: "company", Installation: "agent"}
	if err := r.ConfigureInstallation(a); err != nil {
		t.Fatal(err)
	}
	auth := r.metaAuthenticator(user).(installationAuth)
	auth.client.Transport = server.Client().Transport
	ctx := context.Background()
	if p, e := auth.Authenticate(ctx, "opaque"); e != nil || p.Subject != "human" || calls != 0 {
		t.Fatal("misdirected user token")
	}
	if p, e := auth.Authenticate(ctx, token); e != nil || p.Subject != subject || p.Role != "viewer" || p.Organization != "company" {
		t.Fatal("invalid service principal")
	}
	for _, s := range []int{403, 307, 200} {
		status = s
		subject = "svc:wrong"
		if _, e := auth.Authenticate(ctx, token); e == nil {
			t.Fatal("invalid decision accepted")
		}
	}
	if calls != 4 {
		t.Fatal("redirect followed or decision reused")
	}
}
