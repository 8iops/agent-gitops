package main

import (
	"context"
	"encoding/json"
	"net/http"
	"net/http/httptest"
	"strings"
	"testing"
	"time"

	"github.com/modelcontextprotocol/go-sdk/mcp"
)

// Exercise the client handshake, service authorization and workspace transition
// together. Identity and the controller are isolated fixtures.
func TestMerchantCloudConsumer(t *testing.T) {
	p := fixture(t, func(r *http.Request) (*http.Response, error) {
		if r.URL.Path != "/agent/observe" || !strings.HasPrefix(r.URL.Host, "merchant-wed2c-a.") || r.Header.Get("Authorization") != "" {
			t.Error("unexpected controller call or forwarded portal credential")
		}
		return reply(`{"workspace":"A","platform":"wed2c","page":"home","ready":"complete","health":"ready","url":"private-value"}`), nil
	})
	p.targets["wed2c:b"].paused = true
	server := httptest.NewTLSServer(p.handler())
	defer server.Close()
	transport := server.Client().Transport
	httpClient := &http.Client{Transport: route(func(r *http.Request) (*http.Response, error) {
		r = r.Clone(r.Context())
		r.Header.Set("Authorization", "Bearer good")
		return transport.RoundTrip(r)
	}), CheckRedirect: noRedirect}
	ctx, cancel := context.WithTimeout(context.Background(), 8*time.Second)
	defer cancel()
	client := mcp.NewClient(&mcp.Implementation{Name: "merchant-consumer", Version: "1"}, nil)
	session, err := client.Connect(ctx, &mcp.StreamableClientTransport{Endpoint: server.URL + "/mcp", HTTPClient: httpClient, DisableStandaloneSSE: true, MaxRetries: -1}, nil)
	if err != nil {
		t.Fatal(err)
	}
	defer session.Close()
	tools, err := session.ListTools(ctx, nil)
	if err != nil || tools.NextCursor != "" {
		t.Fatalf("discovery failed: %v", err)
	}
	required := map[string]bool{"merchant_list": true, "merchant_batch_status": true, "merchant_observe": true}
	for _, tool := range tools.Tools {
		if required[tool.Name] && tool.Annotations != nil && tool.Annotations.ReadOnlyHint {
			delete(required, tool.Name)
		}
	}
	if len(required) > 0 {
		t.Fatalf("missing read-only tools: %v", required)
	}
	call := func(name string, args map[string]any) string {
		t.Helper()
		result, err := session.CallTool(ctx, &mcp.CallToolParams{Name: name, Arguments: args})
		if err != nil || result.IsError {
			t.Fatalf("call %s failed: %v", name, err)
		}
		raw, err := json.Marshal(result.StructuredContent)
		if err != nil || strings.Contains(string(raw), "private-value") {
			t.Fatal("unexpected content")
		}
		return string(raw)
	}
	if !strings.Contains(call("merchant_list", map[string]any{}), `"wed2c:a"`) {
		t.Fatal("missing workspace")
	}
	batch := call("merchant_batch_status", map[string]any{"workspaces": []string{"wed2c:a", "wed2c:b"}})
	if !strings.Contains(batch, `"status":"observed"`) || !strings.Contains(batch, `"status":"skipped"`) {
		t.Fatal("batch did not respect takeover")
	}
	if !strings.Contains(call("merchant_observe", map[string]any{"workspace": "wed2c:a"}), `"health":"ready"`) {
		t.Fatal("no Stagehand signal")
	}
}
