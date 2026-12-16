package main

import (
	"context"
	"encoding/json"
	"net/http"
	"net/http/httptest"
	"testing"

	"github.com/modelcontextprotocol/go-sdk/mcp"
)

type transport struct{ h http.Handler }

func (tr transport) RoundTrip(r *http.Request) (*http.Response, error) {
	w := httptest.NewRecorder()
	tr.h.ServeHTTP(w, r)
	return w.Result(), nil
}
func fixture(t *testing.T, mode string) reader {
	t.Helper()
	b := binding{identity{"town-test-host", "11111111-1111-1111-1111-111111111111", "22222222-2222-2222-2222-222222222222"}, 6221069, 33}
	h := http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		if r.Method != "GET" || r.Host != "installation" || r.Header.Get("Authorization") != "" || r.Header.Get("X-RE8CH-Tenant") != "" {
			t.Error("bad upstream request")
		}
		bound := b
		item := resource{ID: 100, Number: 999, URL: issueURL, Body: "issue"}
		if mode == "app" {
			bound.App++
		}
		if mode == "installation" {
			bound.Installation++
		}
		if mode == "guest" {
			bound.User = b.UID
		}
		if mode == "pr" {
			item.PR = json.RawMessage("{}")
		}
		if mode == "issue" {
			item.Number++
		}
		switch r.URL.Path {
		case apiPath + "999":
		case apiPath + "comments/77":
			item = resource{ID: 77, URL: issueURL + "#issuecomment-77", Parent: "https://api.github.com" + apiPath + "999", Body: "challenge"}
			if mode == "comment" {
				item.ID++
			}
			if mode == "parent" {
				item.Parent += "0"
			}
			if mode == "url" {
				item.URL += "1"
			}
		default:
			t.Error("unexpected upstream path")
		}
		// Marshal a GitHub issue with an absent pull_request field.
		raw, _ := json.Marshal(item)
		var obj map[string]any
		json.Unmarshal(raw, &obj)
		if item.PR == nil {
			delete(obj, "pull_request")
		}
		json.NewEncoder(w).Encode(map[string]any{"binding": bound, "resource": obj})
	})
	return reader{b, &http.Client{Transport: transport{h}}}
}
func TestMCP(t *testing.T) {
	ctx := context.Background()
	c := mcp.NewClient(&mcp.Implementation{Name: "guest", Version: "1"}, nil)
	session, err := c.Connect(ctx, &mcp.StreamableClientTransport{Endpoint: "http://127.0.0.1:8768/mcp", DisableStandaloneSSE: true, HTTPClient: &http.Client{Transport: transport{handler(fixture(t, ""))}}}, nil)
	if err != nil {
		t.Fatal(err)
	}
	defer session.Close()
	tools, err := session.ListTools(ctx, nil)
	if err != nil || len(tools.Tools) != 1 || tools.Tools[0].Name != "fetch_issue" {
		t.Fatal(err)
	}
	for _, comment := range []bool{false, true} {
		input := map[string]any{"repository_full_name": repo, "issue_number": 999}
		if comment {
			input["comment_id"] = 77
		}
		out, err := session.CallTool(ctx, &mcp.CallToolParams{Name: "fetch_issue", Arguments: input})
		if err != nil || out.IsError {
			t.Fatalf("tool failed %v %v", err, out)
		}
		v := out.StructuredContent.(map[string]any)
		if v["url"] != issueURL || v["issue"].(map[string]any)["issue_number"] != float64(999) {
			t.Fatal("probe incompatible")
		}
		if comment && v["comment"].(map[string]any)["body"] != "challenge" {
			t.Fatal("no exact comment")
		}
	}
}
func TestDenied(t *testing.T) {
	id := int64(77)
	for _, mode := range []string{"app", "installation", "guest", "pr", "issue", "parent", "url", "comment"} {
		if _, _, err := fixture(t, mode).fetch(context.Background(), nil, args{repo, 999, &id}); err == nil {
			t.Fatal(mode)
		}
	}
	service := fixture(t, "")
	zero := int64(0)
	for _, a := range []args{{"another/repo", 999, nil}, {repo, 998, nil}, {repo, 999, &zero}} {
		if _, _, err := service.fetch(context.Background(), nil, a); err == nil {
			t.Fatal("target scope")
		}
	}
	for _, key := range []string{"Authorization", "Proxy-Authorization", "Cookie", "X-RE8CH-Tenant", "Origin"} {
		req := httptest.NewRequest("POST", "http://127.0.0.1:8768/mcp", nil)
		req.Header.Set(key, "forbidden")
		w := httptest.NewRecorder()
		handler(service).ServeHTTP(w, req)
		if w.Code != 403 {
			t.Fatal(key)
		}
	}
}
