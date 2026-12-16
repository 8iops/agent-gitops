package main

import (
	"context"
	"github.com/modelcontextprotocol/go-sdk/mcp"
	"net/http"
	"net/http/httptest"
	"sync/atomic"
	"testing"
)

func TestChallenge(t *testing.T) {
	for _, mode := range []string{"ok", "assignment", "seen", "changed", "wrong-body", "missing", "wrong-id", "ambiguous", "truncated", "wrong-role"} {
		t.Run(mode, func(t *testing.T) {
			server := mcp.NewServer(&mcp.Implementation{Name: "mail", Version: "1"}, nil)
			var calls, reads atomic.Int32
			subject := "[8i HC123] courier TEST"
			search, challenge := "", "HC123-TEST"
			if mode == "assignment" {
				subject = "[8i HC351] courier TEST"
				search = "[8i HC351] courier"
				challenge = ""
			} else {
				search = subject
			}
			mcp.AddTool(server, &mcp.Tool{Name: "mail_query", Description: "search"}, func(_ context.Context, _ *mcp.CallToolRequest, args map[string]any) (*mcp.CallToolResult, any, error) {
				n := calls.Add(1)
				if args["action"] != "search" || args["connectionRef"] != "own" || args["text"] != search {
					t.Error("invalid search")
				}
				flags := map[string]any{}
				if mode == "seen" || mode == "changed" && n == 2 {
					flags["$seen"] = true
				}
				row := map[string]any{"keywords": flags, "subject": subject, "id": "one"}
				if mode == "wrong-role" {
					row["subject"] = "[8i HC123] host TEST"
				}
				rows := []any{row}
				if mode == "ambiguous" {
					rows = append(rows, row)
				}
				if mode == "missing" {
					rows = nil
				}
				return nil, map[string]any{"items": rows, "truncated": false, "mayHaveMore": false}, nil
			})
			mcp.AddTool(server, &mcp.Tool{Name: "mail_read", Description: "read"}, func(_ context.Context, _ *mcp.CallToolRequest, args map[string]any) (*mcp.CallToolResult, any, error) {
				reads.Add(1)
				if len(args) != 2 || args["emailId"] != "one" || args["connectionRef"] != "own" {
					t.Error("invalid read")
				}
				value, id := "untrusted HC123-TEST in body", "one"
				if mode == "assignment" {
					value = "HC351-TEST"
				}
				if mode == "wrong-body" {
					value = "HC123-TESTX"
				}
				if mode == "wrong-id" {
					id = "other"
				}
				return nil, map[string]any{"truncated": mode == "truncated", "items": []any{map[string]any{"id": id, "subject": subject, "textBody": []any{map[string]any{"partId": "p"}}, "bodyValues": map[string]any{"p": map[string]any{"value": value}}}}}, nil
			})
			h := mcp.NewStreamableHTTPHandler(func(*http.Request) *mcp.Server { return server }, &mcp.StreamableHTTPOptions{Stateless: true})
			live := httptest.NewServer(h)
			defer live.Close()
			ctx := context.Background()
			s, err := connect(ctx, &authTransport{Base: http.DefaultTransport, Token: "fixture", Organization: "re8ch", Endpoint: live.URL})
			if err != nil {
				t.Fatal(err)
			}
			defer s.Close()
			proof, err := verifyChallenge(ctx, s, "own", binding{TestAgent: "town-test-courier", ActiveOrganization: "re8ch", Challenge: challenge, Assignment: mode == "assignment", User: "subject", Runtime: "runtime"})
			if mode == "ok" || mode == "assignment" {
				if err != nil || len(proof) != 64 || calls.Load() != 2 || reads.Load() != 1 {
					t.Fatalf("read: %v", err)
				}
			} else if err != noProof || proof != "" {
				t.Fatal("unexpected proof")
			}
			if (mode == "seen" || mode == "missing" || mode == "ambiguous" || mode == "wrong-role") && reads.Load() != 0 {
				t.Error("opened wrong mail")
			}
		})
	}
}
