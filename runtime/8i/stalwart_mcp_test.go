//go:build providerqa

package eighti

import (
	"context"
	"encoding/json"
	"net/http"
	"net/http/httptest"
	"strings"
	"testing"

	"github.com/modelcontextprotocol/go-sdk/mcp"
)

func mailClient(t *testing.T, url, subject string) *mcp.ClientSession {
	t.Helper()
	client := &http.Client{Transport: bearerTransport{subject}}
	cs, err := mcp.NewClient(&mcp.Implementation{Name: "catalog-mail-check", Version: "1"}, nil).Connect(context.Background(), &mcp.StreamableClientTransport{Endpoint: url + "/mcp", HTTPClient: client, DisableStandaloneSSE: true}, nil)
	if err != nil {
		t.Fatal(err)
	}
	t.Cleanup(func() { cs.Close() })
	return cs
}

func TestStalwartDiscovery(t *testing.T) {
	auth := authFunc(func(_ context.Context, role string) (Principal, error) {
		return Principal{"tester", "customer", role}, nil
	})
	var spec struct {
		Paths map[string]map[string]struct {
			ID   string `json:"operationId"`
			Body struct {
				Content map[string]struct {
					Schema any `json:"schema"`
				} `json:"content"`
			} `json:"requestBody"`
		}
	}
	if err := json.Unmarshal(StalwartOpenAPI, &spec); err != nil {
		t.Fatal(err)
	}
	for _, role := range []string{"admin", "operator", "viewer"} {
		t.Run(role, func(t *testing.T) {
			r := &Runtime{}
			r.stalwart = &StalwartConfig{}
			srv := httptest.NewServer(r.Handler(auth))
			t.Cleanup(srv.Close)
			cs := mailClient(t, srv.URL, role)
			tools, err := cs.ListTools(context.Background(), nil)
			if err != nil {
				t.Fatal(err)
			}
			got := map[string]any{}
			for _, tool := range tools.Tools {
				if strings.HasPrefix(tool.Name, "stalwart_") {
					got[tool.Name] = tool.InputSchema
				}
			}
			if _, ok := got["stalwart_connections"]; !ok {
				t.Fatal("missing connection discovery")
			}
			delete(got, "stalwart_connections")
			for path, methods := range spec.Paths {
				if strings.HasPrefix(path, "/v1/admin/") && role != "admin" {
					continue
				}
				post := methods["post"]
				key := "stalwart_" + post.ID
				expected, _ := json.Marshal(post.Body.Content["application/json"].Schema)
				actual, _ := json.Marshal(got[key])
				if string(expected) != string(actual) {
					t.Fatalf("missing or mismatched schema %s", key)
				}
				delete(got, key)
			}
			if len(got) != 0 {
				t.Fatalf("unexpected tools %v", got)
			}
		})
	}
}

func callMailTool(t *testing.T, session *mcp.ClientSession, name string, args map[string]any, status int) map[string]any {
	t.Helper()
	res, err := session.CallTool(context.Background(), &mcp.CallToolParams{Name: "stalwart_" + name, Arguments: args})
	if err != nil {
		t.Fatal(err)
	}
	encoded, _ := json.Marshal(res.StructuredContent)
	var receipt struct {
		OperationID string
		Status      int
		Response    map[string]any
	}
	if json.Unmarshal(encoded, &receipt) != nil || !strings.HasPrefix(receipt.OperationID, "op_") || receipt.Status != status || res.IsError != (status >= 400) || strings.Contains(string(encoded), "provider-only-fixture") {
		t.Fatalf("unexpected MCP receipt for %s: %s", name, encoded)
	}
	return receipt.Response
}

func checkMailDiscovery(t *testing.T, cs *mcp.ClientSession, ref string, want bool) {
	t.Helper()
	result, err := cs.CallTool(context.Background(), &mcp.CallToolParams{Name: "stalwart_connections", Arguments: map[string]any{}})
	if err != nil || result.IsError {
		t.Fatal("discovery failed", err)
	}
	data, _ := json.Marshal(result.StructuredContent)
	if strings.Contains(string(data), ref) != want || strings.Contains(string(data), "credential://") {
		t.Fatal("unexpected connection visibility")
	}
}
