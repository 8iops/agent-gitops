//go:build providerqa

package eighti

import (
	"bytes"
	"context"
	"encoding/json"
	"errors"
	"net/http"
	"strings"

	"github.com/modelcontextprotocol/go-sdk/mcp"
)

// Only the embedded, mounted POST operations can become tools. No caller can
// select the upstream, pass authorization headers, or substitute an identity.
func (r *Runtime) addStalwartTools(server *mcp.Server, management bool) {
	mcp.AddTool(server, &mcp.Tool{Name: "stalwart_connections", Description: "List your active Stalwart connection references and granted scopes. Use connectionRef for mail operations."}, func(ctx context.Context, _ *mcp.CallToolRequest, _ struct{}) (*mcp.CallToolResult, any, error) {
		p := principal(ctx)
		if !validPrincipal(p) {
			return nil, nil, errors.New("identity required")
		}
		list, err := r.ownConnections(ctx, p)
		if err != nil {
			return nil, nil, errors.New("connection listing unavailable")
		}
		out := []map[string]any{}
		for _, c := range list {
			if c.State != "Ready" || (!management && subset([]string{"admin.manage"}, c.Scopes)) {
				continue
			}
			binding, err := r.resolveBinding(ctx, p, c.Ref)
			if err != nil {
				continue
			}
			out = append(out, map[string]any{"connectionRef": c.Ref, "scopes": c.Scopes, "expiresAt": binding.Access.ExpiresAt})
		}
		return nil, map[string]any{"connections": out}, nil
	})
	var doc struct {
		Paths map[string]struct {
			Post struct {
				ID      string `json:"operationId"`
				Summary string `json:"summary"`
				Body    struct {
					Content map[string]struct {
						Schema map[string]any `json:"schema"`
					} `json:"content"`
				} `json:"requestBody"`
			} `json:"post"`
		} `json:"paths"`
	}
	if json.Unmarshal(StalwartOpenAPI, &doc) != nil || len(doc.Paths) != len(stalwartPaths) {
		panic("Stalwart contract differs from mounted operations")
	}
	for _, path := range stalwartPaths {
		op := doc.Paths[path].Post
		schema := op.Body.Content["application/json"].Schema
		if op.ID == "" || schema == nil {
			panic("missing Stalwart operation schema")
		}
		admin := strings.HasPrefix(path, "/v1/admin/")
		if admin && !management {
			continue
		}
		tool := &mcp.Tool{Name: "stalwart_" + op.ID, Description: op.Summary, InputSchema: schema}
		server.AddTool(tool, func(ctx context.Context, call *mcp.CallToolRequest) (*mcp.CallToolResult, error) {
			p := principal(ctx)
			if !validPrincipal(p) || admin && p.Role != "admin" {
				return nil, errors.New("Stalwart operation denied")
			}
			req, err := http.NewRequestWithContext(ctx, http.MethodPost, path, bytes.NewReader(call.Params.Arguments))
			if err != nil {
				return nil, errors.New("invalid Stalwart operation")
			}
			req.Header.Set("Content-Type", "application/json")
			id := randomID("op_")
			out := &componentResponse{header: make(http.Header), Code: 200}
			r.serveStalwart(out, req, p, id)
			if out.overflow || !json.Valid(out.Body.Bytes()) {
				return nil, errors.New("Stalwart response unavailable: " + id)
			}
			receipt := map[string]any{"operationId": id, "status": out.Code, "response": json.RawMessage(out.Body.Bytes())}
			text, err := json.Marshal(receipt)
			if err != nil {
				return nil, err
			}
			return &mcp.CallToolResult{IsError: out.Code >= 400, StructuredContent: receipt, Content: []mcp.Content{&mcp.TextContent{Text: string(text)}}}, nil
		})
	}
}
