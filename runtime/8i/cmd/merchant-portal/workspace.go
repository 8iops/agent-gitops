package main

import (
	"bytes"
	"context"
	"encoding/json"
	"errors"
	"io"
	"net"
	"net/http"
	"regexp"
	"strings"
	"sync"
)

var platforms = map[string]bool{
	"wed2c": true, "ebay": true, "amazon": true, "jd": true, "taobao": true, "metricool": true,
	"meta": true, "youtube": true, "tiktok": true, "instagram": true, "cj": true, "admitad": true,
	"hypersku": true, "wiio": true, "eprolo": true, "sourcinbox": true, "litcommerce": true, "channable": true,
}
var accountID = regexp.MustCompile("^[a-z][a-z0-9-]{0,15}$")

var blocked = errors.New("workspace under human control, busy or unavailable for this action")
var failed = errors.New("workspace unavailable")
var invalid = errors.New("unsupported workspace or action")

type workspace struct {
	ownerDial                             func(context.Context) (net.Conn, error)
	platform, account, host, consoleToken string
	client                                *http.Client
	*control
}
type control struct {
	shared                          bool
	mu, manual                      sync.Mutex
	owner                           string
	stream                          context.CancelFunc
	paused, operatorBusy, agentBusy bool
}

func (w *workspace) allowed(page string) bool {
	return page == "home" || w.platform == "wed2c" && (page == "store" || page == "orders" || page == "share")
}
func (w *workspace) request(ctx context.Context, path string, args map[string]any) (map[string]any, error) {
	if w.consoleToken != "" || w.ownerDial != nil {
		if (path == "/operator/take" || path == "/operator/resume") && len(args) == 0 {
			return map[string]any{"workspace": w.platform + ":" + w.account}, nil
		}
		return nil, invalid
	}
	// Paths and payloads are reconstructed from closed operation vocabularies.
	if w.shared && (strings.HasPrefix(path, "/agent/") || path == "/operator/open" || path == "/operator/focus") {
		args["platform"] = w.platform
	}
	body, err := json.Marshal(args)
	if err != nil {
		return nil, invalid
	}
	req, err := http.NewRequestWithContext(ctx, "POST", w.host+path, bytes.NewReader(body))
	if err != nil {
		return nil, failed
	}
	req.Header.Set("Content-Type", "application/json")
	resp, err := w.client.Do(req)
	if err != nil {
		return nil, failed
	}
	defer resp.Body.Close()
	if resp.StatusCode == 409 {
		return nil, blocked
	}
	if resp.StatusCode != 200 {
		return nil, failed
	}
	limit := int64(4096)
	b, err := io.ReadAll(io.LimitReader(resp.Body, limit+1))
	if err != nil || int64(len(b)) > limit {
		return nil, failed
	}
	var v struct {
		Platform, Workspace, Page, Ready, Health string
		WindowID, TabCount                       int32
	}
	if json.Unmarshal(b, &v) != nil {
		return nil, failed
	}
	out := map[string]any{"workspace": w.platform + ":" + w.account}
	if strings.HasPrefix(path, "/agent/") || path == "/operator/focus" {
		if v.Platform != w.platform || v.Workspace != strings.ToUpper(w.account) {
			return nil, failed
		}
		if !w.allowed(v.Page) && v.Page != "launcher" && v.Page != "login" && v.Page != "private" && v.Page != "loading" {
			return nil, failed
		}
		if v.Ready != "loading" && v.Ready != "interactive" && v.Ready != "complete" {
			return nil, failed
		}
		out["page"], out["ready"] = v.Page, v.Ready
		if w.shared && (v.WindowID != 0 || v.TabCount != 0 || strings.HasSuffix(path, "/focus")) {
			if v.WindowID <= 0 || v.TabCount <= 0 {
				return nil, failed
			}
			out["windowId"], out["tabCount"] = v.WindowID, v.TabCount
		}
		if path == "/agent/observe" {
			switch v.Health {
			case "network_error", "challenge", "login", "loading", "unknown", "ready":
				out["health"] = v.Health
			default:
				out["health"] = "unknown"
			}
		}
	}
	return out, nil
}
func (w *workspace) agentCall(ctx context.Context, action, page string) (map[string]any, error) {
	args := map[string]any{}
	switch action {
	case "focus":
		if !w.shared || page != "" {
			return nil, invalid
		}
	case "open":
		if w.shared && page == "" {
			action = "focus"
		}
		if page != "" {
			if !w.allowed(page) {
				return nil, invalid
			}
			args["page"] = page
		}
	case "observe", "home":
		if page != "" {
			return nil, invalid
		}
	default:
		return nil, invalid
	}
	w.mu.Lock()
	if w.paused || w.operatorBusy || w.agentBusy {
		w.mu.Unlock()
		return nil, blocked
	}
	w.agentBusy = true
	w.mu.Unlock()
	result, err := w.request(ctx, "/agent/"+action, args)
	w.mu.Lock()
	defer w.mu.Unlock()
	w.agentBusy = false
	if w.paused {
		return nil, blocked
	}
	return result, err
}

// Takeover has priority over an in-flight Agent. The controller arbitrates the
// actual browser commands and also enforces the pause across portal restarts.
func (w *workspace) manualCall(ctx context.Context, action, id string, args map[string]any, live func(string) bool) (map[string]any, error) {
	w.manual.Lock()
	defer w.manual.Unlock()
	if ctx.Err() != nil || !live(id) {
		return nil, blocked
	}
	w.mu.Lock()
	if w.operatorBusy || w.owner != id && (action != "take" || live(w.owner)) {
		w.mu.Unlock()
		return nil, blocked
	}
	if action == "take" {
		w.paused = true
	}
	if action == "resume" && w.agentBusy {
		w.mu.Unlock()
		return nil, blocked
	}
	if w.stream != nil && (action == "resume" || w.owner != id) {
		w.stream()
	}
	w.operatorBusy = true
	w.mu.Unlock()
	result, err := w.request(ctx, "/operator/"+action, args)
	w.mu.Lock()
	defer w.mu.Unlock()
	w.operatorBusy = false
	if err != nil {
		return nil, err
	}
	switch action {
	case "take":
		w.owner = id
	case "resume":
		w.owner = ""
		w.paused = false
	}
	return result, nil
}
func operatorArgs(action string, raw map[string]any, w *workspace) (map[string]any, error) {
	switch action {
	case "take", "resume":
		if len(raw) == 0 {
			return raw, nil
		}
	case "focus":
		if w.shared && len(raw) == 0 {
			return raw, nil
		}
	case "open":
		if w.consoleToken != "" || w.ownerDial != nil {
			return nil, invalid
		}
		if len(raw) == 0 {
			return raw, nil
		}
		if s, ok := raw["page"].(string); ok && len(raw) == 1 && w.allowed(s) {
			return raw, nil
		}
	}
	return nil, invalid
}

// Recovery labels are intentionally absent from the MCP registry.
func (p *portal) shareAccountA() bool {
	root := p.targets["meta:a"]
	if root == nil || root.shared {
		return false
	}
	for _, label := range p.labels {
		w := p.targets[label]
		if w.account == "legacy-a" || (w.account == "a" && strings.TrimPrefix(w.host, "https://merchant-"+w.platform+"-a.") != strings.TrimPrefix(root.host, "https://merchant-meta-a.")) {
			return false
		}
	}
	p.recovery = map[string]*workspace{}
	root.shared = true
	for _, label := range p.labels {
		w := p.targets[label]
		if w.account != "a" || w == root {
			continue
		}
		key := w.platform + ":legacy-a"
		p.recoveryLabels = append(p.recoveryLabels, key)
		p.recovery[key] = w
		p.targets[label] = &workspace{platform: w.platform, account: "a", control: root.control, host: root.host, client: root.client}
	}
	// Virtual shortcuts have no legacy desktop, transport or independent lock.
	if root.host == "https://merchant-meta-a.re8ch-merchant.svc.cluster.local:8787" {
		for _, platform := range []string{
			"x", "linkedin", "threads", "shopify", "tiktokshop", "etsy", "walmart", "1688", "pdd",
			"pinterest", "googlemerchant", "googleads", "ga4", "searchconsole", "impact", "awin",
		} {
			label := platform + ":a"
			p.labels = append(p.labels, label)
			p.targets[label] = &workspace{platform: platform, account: "a", control: root.control, host: root.host, client: root.client}
		}
	}
	return true
}
