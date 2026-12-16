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
		if (githubRead(context.Background(), tr, binding{}) == nil) != good {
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

func TestAssignedCommentRead(t *testing.T) {
	for _, role := range []string{"courier", "host", "scout"} {
		for _, mode := range []string{"ok", "wrong-role", "wrong-id", "wrong-parent", "wrong-task", "missing"} {
			t.Run(role+"/"+mode, func(t *testing.T) {
				server := mcp.NewServer(&mcp.Implementation{Name: "fixture", Version: "1"}, nil)
				mcp.AddTool(server, &mcp.Tool{Name: "fetch_issue", Description: "read"}, func(_ context.Context, _ *mcp.CallToolRequest, args map[string]any) (*mcp.CallToolResult, map[string]any, error) {
					if len(args) != 3 || args["repository_full_name"] != "8iops/agent-gitops" || args["issue_number"] != float64(999) || args["comment_id"] != float64(7775398842) {
						t.Error("invalid assignment request")
					}
					c := map[string]any{"id": int64(7775398842), "url": assignmentURL, "body": "HC352 @8i-" + role + "[bot]"}
					switch mode {
					case "wrong-role":
						c["body"] = "HC352 @8i-" + role + "[bot]other"
					case "wrong-id":
						c["id"] = int64(7775398841)
					case "wrong-parent":
						c["url"] = "https://github.com/8iops/agent-gitops/issues/998#issuecomment-7775398842"
					case "wrong-task":
						c["body"] = "HC351 @8i-" + role + "[bot]"
					case "missing":
						c = nil
					}
					return nil, map[string]any{"url": "https://github.com/8iops/agent-gitops/issues/999", "issue": map[string]any{"issue_number": 999}, "comment": c}, nil
				})
				h := mcp.NewStreamableHTTPHandler(func(*http.Request) *mcp.Server { return server }, &mcp.StreamableHTTPOptions{Stateless: true, JSONResponse: true})
				err := githubRead(context.Background(), testTransport{h}, binding{TestAgent: "town-test-" + role, ActiveOrganization: "re8ch", Assignment: true})
				if (err == nil) != (mode == "ok") {
					t.Fatalf("unexpected assignment outcome: %v", err)
				}
			})
		}
	}
}
