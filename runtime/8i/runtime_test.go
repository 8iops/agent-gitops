package eighti

import (
	"context"
	"encoding/json"
	"github.com/modelcontextprotocol/go-sdk/mcp"
	"net/http"
	"net/http/httptest"
	"strings"
	"testing"
)

type fixtureAuth struct{}

func (fixtureAuth) Authenticate(_ context.Context, token string) (Principal, error) {
	return Principal{Subject: token, Organization: "customer", Role: "operator"}, nil
}
func TestFiveExactProductSchemas(t *testing.T) {
	r := &Runtime{}
	ctx := context.Background()
	a, b := mcp.NewInMemoryTransports()
	ss, e := r.MCP().Connect(ctx, a, nil)
	if e != nil {
		t.Fatal(e)
	}
	defer ss.Close()
	cs, e := mcp.NewClient(&mcp.Implementation{Name: "test", Version: "1"}, nil).Connect(ctx, b, nil)
	if e != nil {
		t.Fatal(e)
	}
	defer cs.Close()
	list, e := cs.ListTools(ctx, nil)
	if e != nil {
		t.Fatal(e)
	}
	if len(list.Tools) != 5 {
		t.Fatal(len(list.Tools))
	}
	for _, tool := range list.Tools {
		want, _ := json.Marshal(productTool(tool.Name).InputSchema)
		actual, _ := json.Marshal(tool.InputSchema)
		if string(want) != string(actual) {
			t.Fatalf("schema differs %s", tool.Name)
		}
	}
}
func TestSessionCannotChangePrincipal(t *testing.T) {
	server := httptest.NewServer((&Runtime{}).Handler(fixtureAuth{}))
	defer server.Close()
	call := func(token, session, body string) *http.Response {
		req, _ := http.NewRequest("POST", server.URL+"/mcp", strings.NewReader(body))
		req.Header.Set("Authorization", "Bearer "+token)
		req.Header.Set("Content-Type", "application/json")
		req.Header.Set("Accept", "application/json, text/event-stream")
		if session != "" {
			req.Header.Set("Mcp-Session-Id", session)
		}
		res, e := server.Client().Do(req)
		if e != nil {
			t.Fatal(e)
		}
		return res
	}
	res := call("owner", "", `{"jsonrpc":"2.0","id":1,"method":"initialize","params":{"protocolVersion":"2025-03-26","clientInfo":{"name":"test","version":"1"},"capabilities":{}}}`)
	session := res.Header.Get("Mcp-Session-Id")
	res.Body.Close()
	if res.StatusCode != 200 || session == "" {
		t.Fatalf("initialize %d", res.StatusCode)
	}
	res = call("other", session, `{"jsonrpc":"2.0","id":2,"method":"tools/list","params":{}}`)
	defer res.Body.Close()
	if res.StatusCode != 403 {
		t.Fatal(res.StatusCode)
	}
}
func TestAnonymousFailsBeforeStore(t *testing.T) {
	req := httptest.NewRequest("POST", "/mcp", strings.NewReader(`{}`))
	w := httptest.NewRecorder()
	(&Runtime{}).Handler(fixtureAuth{}).ServeHTTP(w, req)
	if w.Code != 401 {
		t.Fatal(w.Code)
	}
}
func TestOIDCRejectsUntrustedConfiguration(t *testing.T) {
	for _, issuer := range []string{"http://identity.test", "https://user:pass@identity.test", ""} {
		if _, e := NewOIDC(context.Background(), issuer, "8i", "https://resolver.test"); e == nil {
			t.Fatal("untrusted issuer accepted")
		}
	}
}
