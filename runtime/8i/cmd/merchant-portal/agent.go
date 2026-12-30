package main

import (
	"context"
	"encoding/json"
	"net/http"
	"slices"
	"strings"

	"github.com/modelcontextprotocol/go-sdk/mcp"
)

type actionInput struct {
	Workspace string `json:"workspace"`
	Page      string `json:"page,omitempty"`
}

func result(v any) (*mcp.CallToolResult, any, error) {
	raw, err := json.Marshal(v)
	if err != nil {
		return nil, nil, failed
	}
	return &mcp.CallToolResult{Content: []mcp.Content{&mcp.TextContent{Text: string(raw)}}, StructuredContent: v}, nil, nil
}

// Connectors cache tool schemas across releases. Resolve the live allowlist
// through merchant_list and validate membership in p.targets on every call.
func workspaceSchema() map[string]any {
	return map[string]any{
		"type":        "string",
		"description": "Exact workspace ID returned by merchant_list for this operator.",
		"pattern":     "^[a-z0-9-]+:[a-z][a-z0-9-]{0,15}$",
	}
}

func (p *portal) agent() http.Handler {
	server := mcp.NewServer(&mcp.Implementation{Name: "merchant-portal", Version: "1.0.0"}, nil)
	p.registerBatch(server)
	no := false
	mcp.AddTool(server, &mcp.Tool{Name: "merchant_list", Description: "List configured workspace IDs for this operator.", Annotations: &mcp.ToolAnnotations{ReadOnlyHint: true, DestructiveHint: &no, OpenWorldHint: &no}},
		func(context.Context, *mcp.CallToolRequest, struct{}) (*mcp.CallToolResult, any, error) {
			return result(map[string]any{"workspaces": p.labels})
		})
	for action, description := range map[string]string{
		"observe": "Read the page category, loading state and health. Health is not proof of login.",
		"open":    "Focus the shared platform window when page is omitted. Set page to open a fixed destination. Orders, store and share are only available on Wed2C.",
		"home":    "Open the selected platform homepage.",
		"focus":   "Activate or create the shared Chrome window for this platform. Restore its selected tab without navigating away.",
	} {
		name := "merchant_" + action
		if action == "focus" {
			name = "merchant_focus_window"
			if !slices.ContainsFunc(p.labels, func(label string) bool { return p.targets[label].shared }) {
				continue
			}
		}
		properties := map[string]any{"workspace": workspaceSchema()}
		if action == "open" {
			properties["page"] = map[string]any{"type": "string", "enum": []string{"home", "orders", "store", "share"}}
		}
		open := action != "observe"
		mcp.AddTool(server, &mcp.Tool{Name: name, Description: description,
			InputSchema: map[string]any{"type": "object", "additionalProperties": false, "properties": properties, "required": []string{"workspace"}},
			Annotations: &mcp.ToolAnnotations{ReadOnlyHint: action == "observe", DestructiveHint: &no, OpenWorldHint: &open}},
			func(ctx context.Context, _ *mcp.CallToolRequest, input actionInput) (*mcp.CallToolResult, any, error) {
				target := p.targets[input.Workspace]
				if target == nil {
					return nil, nil, invalid
				}
				out, err := target.agentCall(ctx, action, input.Page)
				if err != nil {
					return nil, nil, err
				}
				return result(out)
			})
	}
	rpc := mcp.NewStreamableHTTPHandler(func(*http.Request) *mcp.Server { return server }, &mcp.StreamableHTTPOptions{Stateless: true, JSONResponse: true})
	return http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		if len(r.Header.Values("Origin")) > 1 || r.Header.Get("Origin") != "" && r.Header.Get("Origin") != p.origin || len(r.Header.Values("X-Re8ch-Tenant")) > 1 || r.Header.Get("X-Re8ch-Tenant") != "" && r.Header.Get("X-Re8ch-Tenant") != "re8ch" {
			w.WriteHeader(403)
			return
		}
		token, ok := strings.CutPrefix(r.Header.Get("Authorization"), "Bearer ")
		if !ok || len(r.Header.Values("Authorization")) != 1 || !p.trusted(r.Context(), token) {
			w.Header().Set("WWW-Authenticate", `Bearer resource_metadata="`+p.origin+resourcePath+`"`)
			w.WriteHeader(401)
			return
		}
		r.Body = http.MaxBytesReader(w, r.Body, 32768)
		rpc.ServeHTTP(w, r)
	})
}
