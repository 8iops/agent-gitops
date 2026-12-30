package main

import (
	"context"
	"errors"
	"sync"
	"time"

	"github.com/modelcontextprotocol/go-sdk/mcp"
)

type batchInput struct {
	Workspaces []string `json:"workspaces,omitempty"`
}

func (p *portal) registerBatch(server *mcp.Server) {
	no := false
	mcp.AddTool(server, &mcp.Tool{
		Name:        "merchant_batch_status",
		Description: "Observe selected workspaces or all configured workspaces when omitted. Skips manual or busy workspaces. Health describes the current page, never proof of login.",
		InputSchema: map[string]any{"type": "object", "additionalProperties": false, "properties": map[string]any{
			"workspaces": map[string]any{"type": "array", "minItems": 1, "uniqueItems": true, "items": workspaceSchema()},
		}},
		Annotations: &mcp.ToolAnnotations{ReadOnlyHint: true, DestructiveHint: &no, OpenWorldHint: &no},
	}, func(ctx context.Context, _ *mcp.CallToolRequest, input batchInput) (*mcp.CallToolResult, any, error) {
		labels := input.Workspaces
		if labels == nil {
			labels = p.labels
		}
		if len(labels) > len(p.labels) {
			return nil, nil, invalid
		}
		for _, label := range labels {
			if p.targets[label] == nil {
				return nil, nil, invalid
			}
		}
		ctx, cancel := context.WithTimeout(ctx, 24*time.Second)
		defer cancel()
		return result(map[string]any{"workspaces": p.batchStatus(ctx, labels, 3*time.Second)})
	})
}

// Share slots across simultaneous MCP requests. Keep the original order even
// when one controller times out or the operator takes over during observation.
func (p *portal) batchStatus(ctx context.Context, labels []string, timeout time.Duration) []map[string]any {
	rows := make([]map[string]any, len(labels))
	var wg sync.WaitGroup
	serial := make(chan struct{}, 1)
	for i, label := range labels {
		rows[i] = map[string]any{"workspace": label, "status": "timeout", "health": "unknown"}
		select {
		case p.batchSlots <- struct{}{}:
			wg.Go(func() {
				defer func() { <-p.batchSlots }()
				if ctx.Err() != nil {
					return
				}
				if p.targets[label].shared {
					select {
					case serial <- struct{}{}:
						defer func() { <-serial }()
					case <-ctx.Done():
						return
					}
				}
				probe, cancel := context.WithTimeout(ctx, timeout)
				defer cancel()
				out, err := p.targets[label].agentCall(probe, "observe", "")
				switch {
				case errors.Is(err, blocked):
					rows[i]["status"] = "skipped"
				case probe.Err() != nil:
					return
				case err != nil:
					rows[i]["status"] = "unavailable"
				default:
					out["status"] = "observed"
					rows[i] = out
				}
			})
		case <-ctx.Done():
		}
	}
	wg.Wait()
	return rows
}
