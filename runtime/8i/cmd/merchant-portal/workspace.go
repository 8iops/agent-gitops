package main

import (
	"bytes"
	"context"
	"encoding/base64"
	"encoding/json"
	"errors"
	"io"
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
var hostName = regexp.MustCompile("^[a-zA-Z0-9.-]{1,253}$")

var blocked = errors.New("workspace under human control, busy or unavailable for this action")
var failed = errors.New("workspace unavailable")
var invalid = errors.New("unsupported workspace or action")

type workspace struct {
	platform, account, host         string
	client                          *http.Client
	mu, manual                      sync.Mutex
	owner                           string
	paused, operatorBusy, agentBusy bool
}

func (w *workspace) allowed(page string) bool {
	return page == "home" || w.platform == "wed2c" && (page == "store" || page == "orders" || page == "share")
}
func (w *workspace) request(ctx context.Context, path string, args map[string]any) (map[string]any, error) {
	// Paths and payloads are reconstructed from closed operation vocabularies.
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
	if path == "/operator/view" {
		limit = (2 << 20) - 1024
	}
	b, err := io.ReadAll(io.LimitReader(resp.Body, limit+1))
	if err != nil || int64(len(b)) > limit {
		return nil, failed
	}
	var v struct {
		Platform, Workspace, Page, Ready, Site, Data string
		W, H                                         int
		Manual                                       bool
	}
	if json.Unmarshal(b, &v) != nil {
		return nil, failed
	}
	out := map[string]any{"workspace": w.platform + ":" + w.account}
	if path == "/operator/view" {
		if !v.Manual || v.W < 1 || v.W > 4096 || v.H < 1 || v.H > 4096 || !hostName.MatchString(v.Site) && v.Site != "" && v.Site != "起始页" {
			return nil, failed
		}
		jpg, err := base64.StdEncoding.DecodeString(v.Data)
		if err != nil || !bytes.HasPrefix(jpg, []byte{0xff, 0xd8, 0xff}) || !bytes.HasSuffix(jpg, []byte{0xff, 0xd9}) {
			return nil, failed
		}
		out["data"], out["w"], out["h"], out["site"] = v.Data, v.W, v.H, v.Site
	} else if strings.HasPrefix(path, "/agent/") {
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
	}
	return out, nil
}
func (w *workspace) agentCall(ctx context.Context, action, page string) (map[string]any, error) {
	args := map[string]any{}
	switch action {
	case "open":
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
	number := func(key string, low, high float64) bool {
		n, ok := raw[key].(float64)
		return ok && n >= low && n <= high
	}
	switch action {
	case "view", "take", "resume":
		if len(raw) == 0 {
			return raw, nil
		}
	case "open":
		if len(raw) == 0 {
			return raw, nil
		}
		if s, ok := raw["page"].(string); ok && len(raw) == 1 && w.allowed(s) {
			return raw, nil
		}
	case "click", "scroll":
		if number("x", 0, 4095) && number("y", 0, 4095) && (action == "click" && len(raw) == 2 || action == "scroll" && len(raw) == 3 && number("dy", -2000, 2000)) {
			return raw, nil
		}
	case "text":
		if s, ok := raw["text"].(string); len(raw) == 1 && ok && len(s) > 0 && len(s) <= 1024 {
			return raw, nil
		}
	case "key":
		if len(raw) == 1 {
			switch raw["key"] {
			case "Enter", "Tab", "Escape", "Backspace", "Delete", "ArrowLeft", "ArrowRight":
				return raw, nil
			}
		}
	}
	return nil, invalid
}
