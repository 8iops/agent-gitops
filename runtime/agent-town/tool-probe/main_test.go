package main

import (
	"context"
	"encoding/base64"
	"encoding/json"
	"net/http"
	"net/http/httptest"
	"os"
	"path/filepath"
	"strings"
	"testing"
	"time"

	"github.com/modelcontextprotocol/go-sdk/mcp"
)

func fixture(t *testing.T) (binding, string) {
	t.Helper()
	b := binding{File: filepath.Join(t.TempDir(), "session.json"), User: "aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee", Runtime: "11111111-2222-3333-4444-555555555555", CustodyOrganization: "re8ch", ActiveOrganization: "admin"}
	claims := map[string]any{"sub": b.User, "iss": issuer, "aud": "authenticated", "role": "authenticated", "exp": time.Now().Add(time.Hour).Unix()}
	raw, _ := json.Marshal(claims)
	token := "fixture." + base64.RawURLEncoding.EncodeToString(raw) + ".fixture"
	value := map[string]any{"userId": b.User, "runtimeUID": b.Runtime, "organizationRef": b.CustodyOrganization, "custodyRef": "credential://agent-session/" + b.Runtime, "expiresAt": time.Now().Add(time.Hour).UTC().Format(time.RFC3339), "session": map[string]string{"access_token": token, "refresh_token": "not-output"}}
	raw, _ = json.Marshal(value)
	if os.WriteFile(b.File, raw, 0600) != nil {
		t.Fatal("fixture write")
	}
	return b, token
}

func TestSealedCustodyRejectsWrongSubjectModeAndSymlink(t *testing.T) {
	b, token := fixture(t)
	actual, e := load(b)
	if e != nil || actual != token {
		t.Fatal("valid private fixture rejected")
	}
	wrong := b
	wrong.User = b.Runtime
	if _, e := load(wrong); e == nil {
		t.Fatal("foreign subject accepted")
	}
	if os.Chmod(b.File, 0644) != nil {
		t.Fatal("chmod fixture")
	}
	if _, e := load(b); e == nil {
		t.Fatal("broad mode accepted")
	}
	if os.Chmod(b.File, 0600) != nil {
		t.Fatal("chmod fixture")
	}
	alias := b.File + ".alias"
	if os.Symlink(b.File, alias) != nil {
		t.Fatal("symlink fixture")
	}
	b.File = alias
	if _, e := load(b); e == nil {
		t.Fatal("symlink accepted")
	}
}

func TestOfficialSDKRealHTTPDiscoveryReadAndInvalidSignatureDenial(t *testing.T) {
	b, token := fixture(t)
	server := mcp.NewServer(&mcp.Implementation{Name: "fixture", Version: "1"}, nil)
	mcp.AddTool(server, &mcp.Tool{Name: "tenant_self_service_capabilities", Description: "fixture"}, func(context.Context, *mcp.CallToolRequest, struct{}) (*mcp.CallToolResult, any, error) {
		return nil, map[string]any{"tenantRef": "admin", "auditRef": "audit://fixture/read"}, nil
	})
	handler := mcp.NewStreamableHTTPHandler(func(*http.Request) *mcp.Server { return server }, &mcp.StreamableHTTPOptions{Stateless: true})
	live := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		if r.Header.Get("Authorization") != "Bearer "+token {
			w.WriteHeader(401)
			return
		}
		if r.Header.Get("X-RE8CH-Tenant") != "admin" {
			w.WriteHeader(403)
			return
		}
		handler.ServeHTTP(w, r)
	}))
	defer live.Close()
	result, e := verify(context.Background(), b, live.URL, http.DefaultTransport)
	if e != nil {
		t.Fatal("official SDK transport acceptance failed")
	}
	if !result.NegativeAuthRejected || !result.OrganizationMatched || result.ReadStatus != "succeeded" || len(result.Tools) != 1 {
		t.Fatal("receipt did not prove discovery/read/denial")
	}
	raw, _ := json.Marshal(result)
	if strings.Contains(string(raw), token) || strings.Contains(string(raw), "not-output") || strings.Contains(string(raw), "sessionId") {
		t.Fatal("credential/session leaked into receipt")
	}
}

func TestRedirectDoesNotProduceSuccess(t *testing.T) {
	b, token := fixture(t)
	redirected := false
	foreign := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) { redirected = true; w.WriteHeader(200) }))
	defer foreign.Close()
	live := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		if r.Header.Get("Authorization") != "Bearer "+token {
			t.Error("wrong fixture credential")
		}
		http.Redirect(w, r, foreign.URL, http.StatusTemporaryRedirect)
	}))
	defer live.Close()
	if _, e := verify(context.Background(), b, live.URL, http.DefaultTransport); e == nil {
		t.Fatal("redirect accepted")
	}
	if redirected {
		t.Fatal("credential-bearing redirect followed")
	}
}
