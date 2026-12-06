package stalwart

import (
	"context"
	"errors"
	"net/http"
	"net/http/httptest"
	"strings"
	"testing"
	"time"
)

func TestTypedHTTPAdapterUsesNativeJMAPAndFreshBinding(t *testing.T) {
	calls := 0
	upstream := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		calls++
		if r.Header.Get("Authorization") != "Bearer private-fixture" {
			t.Fatal("credential missing")
		}
		if r.URL.Path == "/jmap/session" {
			writeJSON(w, 200, map[string]any{"apiUrl": "/jmap/", "capabilities": map[string]any{collaborationMail: map[string]any{}}, "accounts": map[string]any{"acct": map[string]any{"accountCapabilities": map[string]any{collaborationMail: map[string]any{}}}}})
			return
		}
		writeJSON(w, 200, map[string]any{"methodResponses": []any{[]any{"Mailbox/get", map[string]any{"accountId": "acct", "list": []any{map[string]any{"id": "inbox", "name": "Inbox"}}}, "0"}}})
	}))
	defer upstream.Close()
	h := Handler{Origin: upstream.URL, Resolve: func(ctx context.Context, r *http.Request, ref string) (Principal, Access, error) {
		if r.Header.Get("Authorization") != "Bearer caller" || ref != "connection://own" {
			return Principal{}, Access{}, errors.New("denied")
		}
		return Principal{Tenant: "org", Subject: "user"}, Access{Tenant: "org", Subject: "user", AccountID: "acct", CredentialRef: "opaque", Bearer: "private-fixture", Scopes: []string{"mail.read"}, ExpiresAt: time.Now().Add(time.Minute)}, nil
	}}
	for _, tc := range []struct {
		body, auth string
		status     int
	}{
		{`{"connectionRef":"connection://own"}`, "", 403},
		{`{"connectionRef":"connection://other"}`, "Bearer caller", 403},
		{`{"connectionRef":"connection://own","subject":"other"}`, "Bearer caller", 400},
		{`{"connectionRef":"connection://own"}`, "Bearer caller", 200},
	} {
		r := httptest.NewRequest("POST", "/v1/mail/mailboxes", strings.NewReader(tc.body))
		r.Header.Set("Authorization", tc.auth)
		w := httptest.NewRecorder()
		h.ServeHTTP(w, r)
		if w.Code != tc.status {
			t.Fatalf("status %d: %s", w.Code, w.Body.String())
		}
		if strings.Contains(w.Body.String(), "private-fixture") {
			t.Fatal("credential leaked")
		}
	}
	if calls != 2 {
		t.Fatalf("unauthorized upstream traffic: %d", calls)
	}
}

func TestAdminHTTPProjectsProviderSecretsOut(t *testing.T) {
	provider := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		if r.URL.Path == "/jmap/session" {
			writeJSON(w, 200, map[string]any{"apiUrl": "/jmap/", "capabilities": map[string]any{managementCapability: map[string]any{}}})
			return
		}
		writeJSON(w, 200, map[string]any{"methodResponses": []any{[]any{"x:Account/get", map[string]any{"state": "state", "secret": "top-secret-marker", "privateKeys": []string{"top-private-marker"}, "list": []any{map[string]any{"id": "account", "domainId": "domain", "name": "alice", "credentials": map[string]any{"secret": "row-secret-marker"}, "privateKeys": []string{"row-private-marker"}, "quotas": map[string]any{"maxEmails": float64(100), "secret": "nested-secret-marker"}, "description": map[string]any{"secret": "description-object-marker"}}}}, "admin"}}})
	}))
	defer provider.Close()
	h := Handler{Origin: provider.URL, Resolve: func(ctx context.Context, r *http.Request, ref string) (Principal, Access, error) {
		return Principal{Tenant: "org", Subject: "alice"}, Access{Tenant: "org", Subject: "alice", AccountID: "acct", CredentialRef: "opaque", Bearer: "provider-fixture", Scopes: []string{"admin.manage"}, ExpiresAt: time.Now().Add(time.Hour)}, nil
	}, Management: func(context.Context, Principal, string) bool { return true }, ManagementDomains: func(context.Context, Principal, string) []string { return []string{"domain"} }}
	r := httptest.NewRequest("POST", "/v1/admin/read", strings.NewReader(`{"connectionRef":"connection://admin","object":"Account","id":"account"}`))
	w := httptest.NewRecorder()
	h.ServeHTTP(w, r)
	if w.Code != 200 {
		t.Fatalf("admin read unavailable: %d %s", w.Code, w.Body.String())
	}
	for _, blocked := range []string{"secret", "private", "credentials", "description-object", "marker"} {
		if strings.Contains(w.Body.String(), blocked) {
			t.Fatalf("provider private field reached HTTP response: %s", blocked)
		}
	}
	if !strings.Contains(w.Body.String(), "maxEmails") {
		t.Fatal("allowed quota metadata disappeared")
	}
}
