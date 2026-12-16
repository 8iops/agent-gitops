package main

import (
	"context"
	"github.com/modelcontextprotocol/go-sdk/mcp"
	"net/http"
	"net/http/httptest"
	"testing"
)

type testTransport struct{ h http.Handler }

func (tr testTransport) RoundTrip(r *http.Request) (*http.Response, error) {
	w := httptest.NewRecorder()
	tr.h.ServeHTTP(w, r)
	return w.Result(), nil
}
func TestGitHubToolRead(t *testing.T) {
	for _, good := range []bool{true, false} {
		server := mcp.NewServer(&mcp.Implementation{Name: "fixture", Version: "1"}, nil)
		mcp.AddTool(server, &mcp.Tool{Name: "fetch_issue", Description: "read"}, func(_ context.Context, _ *mcp.CallToolRequest, args map[string]any) (*mcp.CallToolResult, any, error) {
			if args["repository_full_name"] != "8iops/agent-gitops" || args["issue_number"] != float64(999) {
				t.Error("unexpected target")
			}
			number := 999
			if !good {
				number++
			}
			return nil, map[string]any{"url": "https://github.com/8iops/agent-gitops/issues/999", "issue": map[string]any{"issue_number": number}}, nil
		})
		h := mcp.NewStreamableHTTPHandler(func(*http.Request) *mcp.Server { return server }, &mcp.StreamableHTTPOptions{Stateless: true, JSONResponse: true})
		tr := testTransport{http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
			if r.Header.Get("Authorization") != "" || r.Header.Get("X-RE8CH-Tenant") != "" {
				t.Error("tenant headers crossed connector boundary")
			}
			h.ServeHTTP(w, r)
		})}
		if (githubRead(context.Background(), tr) == nil) != good {
			t.Fatal("wrong GitHub outcome")
		}
	}
}
func checkMailbox(ctx context.Context, s *mcp.ClientSession, names []string, subject string) error {
	return inspectMailbox(ctx, s, names, subject, func(string) error { return nil })
}
func TestOwnMailboxOnly(t *testing.T) {
	for _, agent := range []string{"11111111-1111-4111-8111-111111111111", "22222222-2222-4222-8222-222222222222", "33333333-3333-4333-8333-333333333333"} {
		server := mcp.NewServer(&mcp.Implementation{Name: "fixture", Version: "1"}, nil)
		mcp.AddTool(server, &mcp.Tool{Name: "collaboration_connection", Description: "list"}, func(_ context.Context, _ *mcp.CallToolRequest, args map[string]any) (*mcp.CallToolResult, any, error) {
			if args["action"] != "list" {
				t.Error("not list")
			}
			return nil, map[string]any{"truncated": false, "connections": []any{map[string]any{"state": "Ready", "agentIdentityRef": agent, "bindingOwner": "current_authenticated_subject", "connectionRef": "fixture", "scopes": []string{"mail.read"}}}}, nil
		})
		mcp.AddTool(server, &mcp.Tool{Name: "mail_query", Description: "list"}, func(_ context.Context, _ *mcp.CallToolRequest, args map[string]any) (*mcp.CallToolResult, any, error) {
			if args["action"] != "list" || args["connectionRef"] != "fixture" {
				t.Error("unexpected lookup")
			}
			return nil, map[string]any{"items": []any{map[string]any{"id": "fixture-inbox"}}}, nil
		})
		h := mcp.NewStreamableHTTPHandler(func(*http.Request) *mcp.Server { return server }, &mcp.StreamableHTTPOptions{Stateless: true})
		live := httptest.NewServer(h)
		defer live.Close()
		ctx := context.Background()
		s, err := connect(ctx, &authTransport{Base: http.DefaultTransport, Token: "fixture", Organization: "re8ch", Endpoint: live.URL})
		if err != nil {
			t.Fatal(err)
		}
		names := []string{"mail_query", "collaboration_connection", "mail_read"}
		if checkMailbox(ctx, s, names, agent) != nil || checkMailbox(ctx, s, names, "44444444-4444-4444-8444-444444444444") == nil || checkMailbox(ctx, s, names[:2], agent) == nil {
			t.Fatal("wrong mailbox outcome")
		}
		s.Close()
	}
}
