package catalogadapter

import (
	"context"
	"encoding/json"
	"errors"
	"io"
	"net/http"
	"net/http/httptest"
	"strings"
	"testing"

	eighti "github.com/8iops/agent-gitops/runtime/8i"
)

type shadowFixture struct {
	grants []eighti.DirectoryGrant
	calls  int
}

func (f *shadowFixture) Grants(_ context.Context, p eighti.Principal) ([]eighti.DirectoryGrant, error) {
	if p.Organization != "8iops" {
		return nil, denied
	}
	return f.grants, nil
}
func (f *shadowFixture) Read(_ context.Context, p eighti.Principal, g eighti.DirectoryGrant, raw string) (string, error) {
	f.calls++
	if raw != "delegated" || g.Name != "oas_list_agents" || p.Subject != "alice" {
		return "", errors.New("internal details")
	}
	return "agents result", nil
}

func TestShadowRevalidatesBeforeEachMCPRequest(t *testing.T) {
	org := "8iops"
	auth := authFunc(func(_ context.Context, token string) (eighti.Principal, error) {
		if token != "user" {
			return eighti.Principal{}, denied
		}
		return eighti.Principal{Organization: org, Subject: "alice", Role: "viewer"}, nil
	})
	f := &shadowFixture{grants: []eighti.DirectoryGrant{{Name: "oas_list_agents"}, {Name: "oas_list_catalog"}}}
	issued := 0
	h := shadowHandler(auth, f, func(_ context.Context, p eighti.Principal, g eighti.DirectoryGrant, user string) (string, error) {
		issued++
		if p.Subject != "alice" || user != "user" {
			return "", denied
		}
		return "delegated", nil
	})
	request := func(body string, status int, headers ...string) string {
		t.Helper()
		r := httptest.NewRequest("POST", "http://127.0.0.1:18081"+ShadowPath, strings.NewReader(body))
		r.Header.Set("Accept", "application/json, text/event-stream")
		r.Header.Set("Content-Type", "application/json")
		r.Header.Set("Authorization", "Bearer user")
		for i := 0; i < len(headers); i += 2 {
			r.Header.Add(headers[i], headers[i+1])
		}
		w := httptest.NewRecorder()
		h.ServeHTTP(w, r)
		if w.Code != status || strings.Contains(w.Body.String(), "internal details") {
			t.Fatal(w.Code, w.Body.String())
		}
		return w.Body.String()
	}
	list := `{"jsonrpc":"2.0","id":1,"method":"tools/list","params":{}}`
	call := `{"jsonrpc":"2.0","id":2,"method":"tools/call","params":{"name":"oas_list_agents","arguments":{}}}`
	request(list, 401, "Authorization", "Bearer user")
	request(list, 403, "Origin", "https://example.test")
	request(list, 403, "X-RE8CH-Tenant", "re8ch")
	org = "re8ch"
	request(list, 403)
	org = "8iops"
	if got := request(list, 200); !strings.Contains(got, "oas_list_agents") || !strings.Contains(got, "oas_list_catalog") {
		t.Fatal(got)
	}
	request(strings.Replace(call, "{}", `{"subject":"someone"}`, 1), 200)
	if issued != 0 {
		t.Fatal("unapproved arguments")
	}
	if got := request(call, 200); !strings.Contains(got, "agents result") {
		t.Fatal(got)
	}
	f.grants = f.grants[1:]
	if got := request(list, 200); strings.Contains(got, "oas_list_agents") || !strings.Contains(got, "oas_list_catalog") {
		t.Fatal(got)
	}
	request(call, 200)
	if issued != 1 || f.calls != 1 {
		t.Fatal("revoked invocation")
	}
	if got := request(strings.Replace(call, "oas_list_agents", "oas_list_catalog", 1), 200); !strings.Contains(got, "directory invocation unavailable") {
		t.Fatal(got)
	}
}

type shadowTransport func(*http.Request) (*http.Response, error)

func (f shadowTransport) RoundTrip(r *http.Request) (*http.Response, error) { return f(r) }

func TestShadowExchange(t *testing.T) {
	client := &http.Client{Transport: shadowTransport(func(r *http.Request) (*http.Response, error) {
		if r.URL.String() != invocationURL || r.Method != "POST" || r.Header.Get("Authorization") != "Bearer installation" || r.Header.Get("Content-Type") != "application/json" || len(r.Header) != 2 {
			t.Fatal("unexpected destination or credentials")
		}
		var data map[string]any
		if json.NewDecoder(r.Body).Decode(&data) != nil || len(data) != 8 || data["subject"] != "alice" || data["activeOrgRef"] != "8iops" || data["subjectToken"] != "user" || data["toolRef"] != "tool" || data["bindingRef"] != "pin" || data["audience"] != "aud" || data["maxTtlSeconds"] != float64(300) {
			t.Fatal("unexpected delegation request")
		}
		if scopes, ok := data["scopes"].([]any); !ok || len(scopes) != 1 || scopes[0] != "agents.read" {
			t.Fatal("unexpected scope")
		}
		return &http.Response{StatusCode: 200, Body: io.NopCloser(strings.NewReader(`{"accessToken":"delegated"}`))}, nil
	})}
	p := eighti.Principal{Subject: "alice", Organization: "8iops"}
	g := eighti.DirectoryGrant{Tool: "tool", Binding: "pin", Audience: "aud", Scope: "agents.read"}
	if v, err := exchange(context.Background(), client, p, g, "user", "installation"); err != nil || v != "delegated" {
		t.Fatal("exchange failed")
	}
	if _, err := exchange(context.Background(), client, p, g, "user", "user"); err == nil {
		t.Fatal("identity substitution")
	}
}

func TestInstallationTLSIdentity(t *testing.T) {
	c := invocationClient()
	tr := c.Transport.(*http.Transport)
	cfg := tr.TLSClientConfig
	if cfg.ServerName != "eighti-invocation.re8ch.com" || cfg.InsecureSkipVerify || tr.Proxy != nil || c.CheckRedirect(nil, nil) != http.ErrUseLastResponse {
		t.Fatal("issuer must use its dedicated verified TLS identity without proxy or redirect")
	}
	if invocationURL != "https://eighti-invocation.tenant-infrastructure.svc:19451/v1/invocation-tokens" {
		t.Fatal("the destination must stay inside the cluster")
	}
}
