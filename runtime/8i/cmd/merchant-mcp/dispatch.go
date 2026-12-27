package main

import (
	"context"
	"encoding/json"
	"errors"
	"io"
	"net"
	"net/http"
	"time"
)

func socketClient(path string) *http.Client {
	return &http.Client{Timeout: 22 * time.Second,
		CheckRedirect: func(*http.Request, []*http.Request) error { return http.ErrUseLastResponse },
		Transport: &http.Transport{DialContext: func(ctx context.Context, _, _ string) (net.Conn, error) {
			return (&net.Dialer{}).DialContext(ctx, "unix", path)
		}}}
}

var paused = errors.New("operator takeover, busy or action unavailable")
var unavailable = errors.New("workspace unavailable")

func invoke(ctx context.Context, client *http.Client, workspace, action string) (json.RawMessage, error) {
	// Never forward caller headers, arguments or URLs into the browser pod.
	req, err := http.NewRequestWithContext(ctx, http.MethodPost, "http://controller/agent/"+action, nil)
	if err != nil {
		return nil, unavailable
	}
	resp, err := client.Do(req)
	if err != nil {
		return nil, unavailable
	}
	defer resp.Body.Close()
	if resp.StatusCode == 409 {
		return nil, paused
	}
	if resp.StatusCode != 200 {
		return nil, unavailable
	}
	data, err := io.ReadAll(io.LimitReader(resp.Body, 2049))
	if err != nil || len(data) > 2048 {
		return nil, unavailable
	}
	var v struct {
		Workspace, Page, Ready, Button, Opened string
		TitleVerified                          bool
	}
	if json.Unmarshal(data, &v) != nil {
		return nil, unavailable
	}
	// Reconstruct the response from the reviewed vocabulary only.
	out := map[string]any{"workspace": workspace}
	switch action {
	case "open":
		if v.Opened != "mms.pinduoduo.com" {
			return nil, unavailable
		}
		out["opened"] = v.Opened
	case "home":
		if v.Page != "launcher" {
			return nil, unavailable
		}
		out["page"] = v.Page
	case "observe":
		if v.Workspace != workspace || v.Ready != "loading" && v.Ready != "interactive" && v.Ready != "complete" {
			return nil, unavailable
		}
		out["ready"], out["page"] = v.Ready, v.Page
		out["actions"] = []string{}
		switch v.Page {
		case "launcher":
			if v.Button == "打开拼多多商家后台" {
				out["button"] = v.Button
				out["actions"] = []string{"open"}
			}
		case "merchant-login":
			out["titleVerified"] = v.TitleVerified
			out["actions"] = []string{"home"}
		case "private":
		default:
			return nil, unavailable
		}
	default:
		return nil, unavailable
	}
	return json.Marshal(out)
}
