package main

import (
	"context"
	"encoding/json"
	"errors"
	"fmt"
	"net/http"
	"strings"
	"testing"
)

func TestAccountA(t *testing.T) {
	p, err := newPortal(config{origin, "test", user, "re8ch-merchant", "meta:a,wed2c:a,jd:b"}, auth{}, func(string) http.RoundTripper {
		return route(func(r *http.Request) (*http.Response, error) {
			var args map[string]string
			if json.NewDecoder(r.Body).Decode(&args) != nil || args["platform"] != "wed2c" || r.URL.Hostname() != "merchant-meta-a.re8ch-merchant.svc.cluster.local" {
				t.Fatal("wrong destination")
			}
			return reply(`{"platform":"wed2c","workspace":"A","page":"orders","ready":"complete"}`), nil
		})
	})
	if err != nil || !p.shareAccountA() {
		t.Fatal(err)
	}
	a := p.targets["wed2c:a"]
	if a.control != p.targets["meta:a"].control || a.control == p.targets["jd:b"].control || p.operatorTarget("wed2c:legacy-a").control == a.control || p.targets["wed2c:legacy-a"] != nil {
		t.Fatal("isolation")
	}
	if _, err := a.agentCall(context.Background(), "open", "orders"); err != nil {
		t.Fatal(err)
	}
	p.targets["meta:a"].paused = true
	if _, err := a.agentCall(context.Background(), "observe", ""); !errors.Is(err, blocked) {
		t.Fatal("manual")
	}
	p = fixture(t, nil)
	p.targets["meta:a"] = p.targets["jd:a"]
	if p.shareAccountA() {
		t.Fatal("namespace drift")
	}
}

func TestWindowFocus(t *testing.T) {
	calls := 0
	p, err := newPortal(config{origin, "test", user, "re8ch-merchant", "meta:a,wed2c:a,jd:b"}, auth{}, func(string) http.RoundTripper {
		return route(func(r *http.Request) (*http.Response, error) {
			if r.URL.Path == "/operator/take" {
				return reply("{}"), nil
			}
			var args map[string]string
			if json.NewDecoder(r.Body).Decode(&args) != nil || args["platform"] != "wed2c" || len(args) != 1 || r.URL.Hostname() != "merchant-meta-a.re8ch-merchant.svc.cluster.local" || (r.URL.Path != "/agent/focus" && r.URL.Path != "/operator/focus") {
				t.Fatalf("bad dispatch %v %v", r.URL, args)
			}
			calls++
			return reply(`{"platform":"wed2c","workspace":"A","page":"private","ready":"complete","windowId":121,"tabCount":4,"url":"private-url"}`), nil
		})
	})
	if err != nil || !p.shareAccountA() {
		t.Fatal(err)
	}
	p.sessions["owner"] = testSession("good")
	h := p.handler()
	const input = `{"workspace":"wed2c:a"}`
	for _, name := range []string{"focus_window", "open"} {
		out := rpc(h, name, input).Body.String()
		if !strings.Contains(out, `"windowId":121`) || !strings.Contains(out, `"tabCount":4`) || strings.Contains(out, "private-url") {
			t.Fatal(out)
		}
	}
	for _, args := range []string{`{"workspace":"jd:b"}`, `{"workspace":"wed2c:legacy-a"}`, `{"workspace":"wed2c:a","windowId":121}`} {
		rpc(h, "focus_window", args)
	}
	op := func(name, body string) int { return post(h, "/operator/"+name, "owner", "", body).Code }
	if op("focus", input) != 409 || op("take", `{"workspace":"meta:a"}`) != 200 || op("focus", input) != 200 || op("focus", `{"workspace":"wed2c:a","platform":"meta"}`) != 400 || op("focus", `{"workspace":"jd:b"}`) != 400 {
		t.Fatal("operator focus scope")
	}
	if !strings.Contains(rpc(h, "focus_window", input).Body.String(), `"isError":true`) || calls != 3 {
		t.Fatal("manual lock")
	}
}

func TestSharedPlatformShortcuts(t *testing.T) {
	p, err := newPortal(config{origin, "test", user, "re8ch-merchant", "meta:a,wed2c:a"}, auth{}, func(string) http.RoundTripper { return nil })
	if err != nil || !p.shareAccountA() {
		t.Fatal(err)
	}
	root := p.targets["meta:a"]
	h := p.handler()
	listed := rpc(h, "list", "{}").Body.String()
	schema := post(h, "/mcp", "", "good", `{"jsonrpc":"2.0","id":1,"method":"tools/list"}`).Body.String()
	if len(p.labels) != 18 || len(p.recovery) != 1 {
		t.Fatal(p.labels)
	}
	for _, platform := range []string{
		"x", "linkedin", "threads", "shopify", "tiktokshop", "etsy", "walmart", "1688", "pdd",
		"pinterest", "googlemerchant", "googleads", "ga4", "searchconsole", "impact", "awin",
	} {
		label := platform + ":a"
		if !strings.Contains(listed, label) || strings.Contains(schema, label) || strings.Contains(schema, platform+":legacy-a") {
			t.Fatal(label, schema)
		}
		w := p.targets[platform+":a"]
		if w == nil || w.control != root.control || w.client != root.client || w.host != root.host || p.operatorTarget(platform+":legacy-a") != nil || p.targets[platform+":b"] != nil {
			t.Fatal(platform)
		}
		root.paused = true
		if _, err := w.agentCall(context.Background(), "open", ""); !errors.Is(err, blocked) {
			t.Fatal(err)
		}
	}
}

func TestMCPWorkspaceRegistry(t *testing.T) {
	var labels []string
	for platform := range platforms {
		labels = append(labels, platform+":a")
	}
	calls := 0
	p, err := newPortal(config{origin, "test", user, "re8ch-merchant", strings.Join(labels, ",")}, auth{}, func(string) http.RoundTripper {
		return route(func(r *http.Request) (*http.Response, error) {
			calls++
			var args map[string]string
			if r.URL.Path != "/agent/focus" || json.NewDecoder(r.Body).Decode(&args) != nil || len(args) != 1 {
				t.Error("unexpected dispatch")
			}
			return reply(fmt.Sprintf(`{"workspace":"A","platform":%q,"page":"private","ready":"complete","windowId":7,"tabCount":1}`, args["platform"])), nil
		})
	})
	if err != nil || !p.shareAccountA() {
		t.Fatal(err)
	}
	h := p.handler()
	schema := post(h, "/mcp", "", "good", `{"jsonrpc":"2.0","id":1,"method":"tools/list"}`).Body.String()
	if strings.Count(schema, `"pattern":`) != 5 || strings.Count(schema, `"enum":`) != 1 || strings.Contains(schema, "maxItems") {
		t.Fatal(schema)
	}
	for _, label := range p.labels {
		res := rpc(h, "open", fmt.Sprintf(`{"workspace":%q}`, label)).Body.String()
		if !strings.Contains(res, fmt.Sprintf(`"workspace":%q`, label)) || !strings.Contains(res, `"windowId":7`) {
			t.Fatal(label, res)
		}
	}
	for _, label := range []string{"meta:legacy-a", "unknown:a", "1688:b", "owner:codex", "https://example.org"} {
		rpc(h, "open", fmt.Sprintf(`{"workspace":%q}`, label))
	}
	if calls != len(p.labels) {
		t.Fatal(calls, p.labels)
	}
}
