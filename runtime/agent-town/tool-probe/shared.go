package main

import (
	"context"
	"errors"
	"net"
	"net/http"
	"os"
	"slices"
	"syscall"
	"time"

	"github.com/modelcontextprotocol/go-sdk/mcp"
)

func validTestAgent(name string) bool {
	return name == "town-test-courier" || name == "town-test-host" || name == "town-test-scout"
}

func readTool(ctx context.Context, s *mcp.ClientSession, name string, args map[string]any) (map[string]any, error) {
	r, err := s.CallTool(ctx, &mcp.CallToolParams{Name: name, Arguments: args})
	if err != nil || r == nil {
		return nil, errors.New("shared tool read failed")
	}
	return capability(r)
}

func checkMailbox(ctx context.Context, s *mcp.ClientSession, names []string, subject string) error {
	bad := errors.New("own mailbox tool unavailable")
	if !uuid.MatchString(subject) {
		return bad
	}
	for _, name := range []string{"collaboration_connection", "mail_query", "mail_read", "stalwart_mail_send"} {
		if !slices.Contains(names, name) {
			return bad
		}
	}
	connections, err := readTool(ctx, s, "collaboration_connection", map[string]any{"action": "list"})
	if err != nil || connections["truncated"] != false {
		return bad
	}
	rows, _ := connections["connections"].([]any)
	ref := ""
	for _, row := range rows {
		c, _ := row.(map[string]any)
		if c["agentIdentityRef"] != subject || c["bindingOwner"] != "current_authenticated_subject" || c["state"] != "Ready" {
			continue
		}
		if ref != "" || c["refreshRequired"] == true {
			return bad
		}
		scopes, _ := c["scopes"].([]any)
		if !slices.Contains(scopes, any("mail.read")) || !slices.Contains(scopes, any("mail.send")) {
			return bad
		}
		ref, _ = c["connectionRef"].(string)
		if ref == "" {
			return bad
		}
	}
	if ref == "" {
		return bad
	}
	boxes, err := readTool(ctx, s, "mail_query", map[string]any{"action": "list", "connectionRef": ref})
	items, _ := boxes["items"].([]any)
	if err != nil || len(items) == 0 {
		return bad
	}
	for _, item := range items {
		box, _ := item.(map[string]any)
		if id, _ := box["id"].(string); id != "" {
			return nil
		}
	}
	return bad
}

// The guest host supplies its own installation-bound MCP socket. Never forward
// the tenant bearer or a caller-selected URL to the GitHub connector.
func checkGitHub(ctx context.Context) error {
	const path = "/root/.re8ch/relay/github.sock"
	bad := errors.New("guest GitHub MCP unavailable")
	info, err := os.Lstat(path)
	if err != nil || info.Mode().Type() != os.ModeSocket || info.Mode().Perm() != 0600 || info.Sys().(*syscall.Stat_t).Uid != 0 {
		return bad
	}
	transport := &http.Transport{DialContext: func(ctx context.Context, network, addr string) (net.Conn, error) {
		return (&net.Dialer{}).DialContext(ctx, "unix", path)
	}}
	defer transport.CloseIdleConnections()
	return githubRead(ctx, transport)
}

func githubRead(ctx context.Context, transport http.RoundTripper) error {
	bad := errors.New("GitHub issue tool unavailable")
	client := &http.Client{Transport: transport, Timeout: 30 * time.Second, CheckRedirect: func(*http.Request, []*http.Request) error { return http.ErrUseLastResponse }}
	session, err := mcp.NewClient(&mcp.Implementation{Name: "agent-github-probe", Version: "1"}, nil).Connect(ctx, &mcp.StreamableClientTransport{Endpoint: "http://127.0.0.1:8768/mcp", HTTPClient: client, DisableStandaloneSSE: true}, nil)
	if err != nil {
		return bad
	}
	defer session.Close()
	found := false
	for tool, e := range session.Tools(ctx, nil) {
		if e != nil {
			return bad
		}
		if tool.Name == "fetch_issue" {
			found = true
			break
		}
	}
	if !found {
		return bad
	}
	v, err := readTool(ctx, session, "fetch_issue", map[string]any{"repository_full_name": "8iops/agent-gitops", "issue_number": 999})
	issue, _ := v["issue"].(map[string]any)
	if err != nil || issue["issue_number"] != float64(999) || v["url"] != "https://github.com/8iops/agent-gitops/issues/999" {
		return bad
	}
	return nil
}
