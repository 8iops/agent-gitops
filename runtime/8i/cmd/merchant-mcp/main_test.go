package main

import (
	"context"
	"encoding/json"
	"errors"
	"net"
	"net/http"
	"net/http/httptest"
	"os"
	"strings"
	"sync/atomic"
	"testing"

	eighti "github.com/8iops/agent-gitops/runtime/8i"
)

type verifier struct{}

func (verifier) Authenticate(_ context.Context, bearer string) (eighti.Principal, error) {
	p := eighti.Principal{Organization: "re8ch", Role: "admin", Subject: "user-a"}
	switch bearer {
	case "bound":
	case "other":
		p.Subject = "user-b"
	case "tenant":
		p.Organization = "admin"
	case "viewer":
		p.Role = "viewer"
	default:
		return eighti.Principal{}, errors.New("no identity")
	}
	return p, nil
}

func TestWorkspace(t *testing.T) {
	dir, err := os.MkdirTemp("/tmp", "merchant-")
	if err != nil {
		t.Fatal(err)
	}
	defer os.RemoveAll(dir)
	sock := dir + "/stagehand.sock"
	listener, err := net.Listen("unix", sock)
	if err != nil {
		t.Fatal(err)
	}
	var hits atomic.Int32
	server := http.Server{Handler: http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		if r.Method != "POST" || r.ContentLength != 0 || r.Header.Get("Authorization") != "" {
			t.Error("forwarded caller data")
		}
		hits.Add(1)
		switch r.URL.Path {
		case "/agent/observe":
			w.Write([]byte(`{"workspace":"A","page":"merchant-login","ready":"complete","titleVerified":true,"title":"do not leak","actions":["do not leak"]}`))
		case "/agent/open":
			w.Write([]byte(`{"opened":"mms.pinduoduo.com"}`))
		case "/agent/home":
			http.Error(w, "do not leak", 409)
		default:
			t.Errorf("bad route %q", r.URL.Path)
		}
	})}
	go server.Serve(listener)
	defer server.Close()
	c := config{"A", "user-a", "https://a.example", "https://id.example", "re8ch", ""}
	h, err := c.handler(verifier{}, socketClient(sock))
	if err != nil {
		t.Fatal(err)
	}
	try := func(token, tenant, method, params string) *httptest.ResponseRecorder {
		t.Helper()
		req := httptest.NewRequest("POST", "https://a.example/mcp", strings.NewReader(`{"jsonrpc":"2.0","id":1,"method":"`+method+`","params":`+params+`}`))
		if token != "" {
			req.Header.Set("Authorization", "Bearer "+token)
		}
		req.Header.Set("X-RE8CH-Tenant", tenant)
		req.Header.Set("Content-Type", "application/json")
		req.Header.Set("Accept", "application/json, text/event-stream")
		w := httptest.NewRecorder()
		h.ServeHTTP(w, req)
		return w
	}
	for token, status := range map[string]int{"": 401, "bad": 401, "other": 403, "tenant": 403, "viewer": 403} {
		if w := try(token, "", "tools/list", "{}"); w.Code != status {
			t.Fatalf("token %q: %d", token, w.Code)
		}
	}
	if try("bound", "wrong-tenant", "tools/list", "{}").Code != 403 {
		t.Fatal("spoofed tenant")
	}
	w := try("bound", "re8ch", "tools/list", "{}")
	var list struct {
		Result struct {
			Tools []struct {
				Name        string
				InputSchema map[string]any
			}
		}
	}
	if w.Code != 200 || json.Unmarshal(w.Body.Bytes(), &list) != nil || len(list.Result.Tools) != 3 {
		t.Fatal(w.Body.String())
	}
	for _, tool := range list.Result.Tools {
		if !strings.HasPrefix(tool.Name, "merchant_a_") || tool.InputSchema["additionalProperties"] != false {
			t.Fatal(tool)
		}
	}
	call := func(tool, args string) string {
		w := try("bound", "", "tools/call", `{"name":"`+tool+`","arguments":`+args+`}`)
		if w.Code != 200 || strings.Contains(w.Body.String(), "do not leak") {
			t.Fatal(w.Body.String())
		}
		return w.Body.String()
	}
	call("merchant_b_open", "{}")
	call("merchant_a_open", `{"url":"https://other.invalid"}`)
	if hits.Load() != 0 {
		t.Fatal("untrusted input reached workspace")
	}
	if s := call("merchant_a_observe", "{}"); !strings.Contains(s, `"titleVerified":true`) {
		t.Fatal(s)
	}
	if s := call("merchant_a_open", "{}"); !strings.Contains(s, "mms.pinduoduo.com") {
		t.Fatal(s)
	}
	if s := call("merchant_a_home", "{}"); !strings.Contains(s, `"isError":true`) || !strings.Contains(s, "takeover") {
		t.Fatal(s)
	}
	if hits.Load() != 3 {
		t.Fatal("unexpected retry or missed action")
	}
	if _, err := invoke(context.Background(), socketClient(sock), "B", "observe"); err == nil {
		t.Fatal("cross-account response")
	}
}
