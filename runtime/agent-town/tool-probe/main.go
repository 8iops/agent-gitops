// agent-tool-probe verifies a sealed agent identity without exposing its session.
package main

import (
	"context"
	"crypto/tls"
	"encoding/base64"
	"encoding/json"
	"errors"
	"flag"
	"fmt"
	"io"
	"net/http"
	"net/url"
	"os"
	"regexp"
	"sort"
	"strings"
	"sync/atomic"
	"syscall"
	"time"

	"github.com/modelcontextprotocol/go-sdk/mcp"
)

const endpoint = "https://tools.service.re8ch.com/tenant-native/mcp"
const issuer = "https://db-rw.re8ch.com/auth/v1"

var uuid = regexp.MustCompile(`^[a-f0-9]{8}(-[a-f0-9]{4}){3}-[a-f0-9]{12}$`)

type binding struct {
	File, User, Runtime, CustodyOrganization, ActiveOrganization, TestAgent, Challenge string
	Assignment                                                                         bool
}
type sealed struct {
	Session struct {
		Access string `json:"access_token"`
	} `json:"session"`
	Expires      time.Time `json:"expiresAt"`
	Custody      string    `json:"custodyRef"`
	Runtime      string    `json:"runtimeUID"`
	Organization string    `json:"organizationRef"`
	User         string    `json:"userId"`
}

func load(b binding) (string, error) {
	if !uuid.MatchString(b.User) || !uuid.MatchString(b.Runtime) || b.CustodyOrganization != "re8ch" || (b.ActiveOrganization != "admin" && b.ActiveOrganization != "re8ch") || !strings.HasPrefix(b.File, "/") {
		return "", errors.New("exact agent custody binding required")
	}
	fd, e := syscall.Open(b.File, syscall.O_RDONLY|syscall.O_NOFOLLOW, 0)
	if e != nil {
		return "", errors.New("private session file unavailable")
	}
	f := os.NewFile(uintptr(fd), "private-session")
	defer f.Close()
	info, e := f.Stat()
	if e != nil {
		return "", errors.New("private session metadata unavailable")
	}
	owner, ok := info.Sys().(*syscall.Stat_t)
	if !ok || owner.Uid != uint32(os.Geteuid()) || !info.Mode().IsRegular() || (info.Mode().Perm() != 0400 && info.Mode().Perm() != 0600) {
		return "", errors.New("private session owner or mode differs")
	}
	raw, e := io.ReadAll(io.LimitReader(f, 32769))
	if e != nil || len(raw) > 32768 {
		return "", errors.New("private session exceeds boundary")
	}
	var v sealed
	if json.Unmarshal(raw, &v) != nil {
		return "", errors.New("invalid custody envelope")
	}
	if v.User != b.User || v.Runtime != b.Runtime || v.Organization != b.CustodyOrganization || v.Custody != "credential://agent-session/"+b.Runtime || !v.Expires.After(time.Now()) {
		return "", errors.New("custody binding or lease differs")
	}
	parts := strings.Split(v.Session.Access, ".")
	if len(parts) != 3 || len(v.Session.Access) > 16384 {
		return "", errors.New("normal agent bearer required")
	}
	raw, e = base64.RawURLEncoding.DecodeString(parts[1])
	if e != nil {
		return "", errors.New("normal bearer claims invalid")
	}
	var c struct {
		Subject  string `json:"sub"`
		Issuer   string `json:"iss"`
		Audience string `json:"aud"`
		Role     string `json:"role"`
		Expires  int64  `json:"exp"`
	}
	if json.Unmarshal(raw, &c) != nil || c.Subject != b.User || c.Issuer != issuer || c.Audience != "authenticated" || c.Role != "authenticated" || c.Expires <= time.Now().Unix() {
		return "", errors.New("normal bearer identity or expiry differs")
	}
	// The upstream, not this local guard, verifies signature/revocation/membership.
	return v.Session.Access, nil
}

type authTransport struct {
	Base                          http.RoundTripper
	Token, Organization, Endpoint string
	Denied                        atomic.Bool
}

func (t *authTransport) RoundTrip(r *http.Request) (*http.Response, error) {
	target, e := url.Parse(t.Endpoint)
	if e != nil || r.URL.Scheme != target.Scheme || r.URL.Host != target.Host || r.URL.Path != target.Path || r.URL.RawQuery != "" {
		return nil, errors.New("unreviewed transport destination")
	}
	copy := r.Clone(r.Context())
	copy.Header = r.Header.Clone()
	copy.Header.Set("Authorization", "Bearer "+t.Token)
	copy.Header.Set("X-RE8CH-Tenant", t.Organization)
	result, e := t.Base.RoundTrip(copy)
	if e == nil && (result.StatusCode == 401 || result.StatusCode == 403) {
		t.Denied.Store(true)
	}
	return result, e
}

type receipt struct {
	AssignmentCommentID  int64    `json:"assignmentCommentId,omitempty"`
	MailProof            string   `json:"mailProof,omitempty"`
	SharedTools          string   `json:"sharedTools,omitempty"`
	Tools                []string `json:"tools"`
	ReadTool             string   `json:"readTool"`
	ReadStatus           string   `json:"readStatus"`
	OrganizationMatched  bool     `json:"organizationMatched"`
	NegativeAuthRejected bool     `json:"negativeAuthRejected"`
	AuditRefs            []string `json:"auditRefs"`
}

func capability(result *mcp.CallToolResult) (map[string]any, error) {
	if result.IsError {
		return nil, errors.New("authorized read returned tool error")
	}
	raw, e := json.Marshal(result.StructuredContent)
	var value map[string]any
	if e == nil && json.Unmarshal(raw, &value) == nil && value != nil {
		return value, nil
	}
	for _, c := range result.Content {
		if t, ok := c.(*mcp.TextContent); ok {
			if json.Unmarshal([]byte(t.Text), &value) == nil && value != nil {
				return value, nil
			}
		}
	}
	return nil, errors.New("authorized read returned no structured capability evidence")
}

func connect(ctx context.Context, t *authTransport) (*mcp.ClientSession, error) {
	client := &http.Client{Transport: t, Timeout: 45 * time.Second, CheckRedirect: func(*http.Request, []*http.Request) error { return http.ErrUseLastResponse }}
	return mcp.NewClient(&mcp.Implementation{Name: "agent-owned-tool-probe", Version: "1.0.0"}, nil).Connect(ctx, &mcp.StreamableClientTransport{Endpoint: t.Endpoint, HTTPClient: client, DisableStandaloneSSE: true}, nil)
}

func verify(ctx context.Context, b binding, upstream string, base http.RoundTripper) (receipt, error) {
	token, e := load(b)
	if e != nil {
		return receipt{}, e
	}
	t := &authTransport{Base: base, Token: token, Organization: b.ActiveOrganization, Endpoint: upstream}
	session, e := connect(ctx, t)
	if e != nil {
		return receipt{}, errors.New("agent MCP initialization failed")
	}
	defer session.Close()
	names := []string{}
	cursor := ""
	for page := 0; page < 32; page++ {
		list, e := session.ListTools(ctx, &mcp.ListToolsParams{Cursor: cursor})
		if e != nil {
			return receipt{}, errors.New("agent tool discovery failed")
		}
		for _, tool := range list.Tools {
			names = append(names, tool.Name)
		}
		cursor = list.NextCursor
		if cursor == "" {
			break
		}
		if page == 31 {
			return receipt{}, errors.New("agent tool catalog exceeded bound")
		}
	}
	sort.Strings(names)
	found := false
	for _, name := range names {
		if name == "tenant_self_service_capabilities" {
			found = true
		}
	}
	if !found {
		return receipt{}, errors.New("required read tool is not granted")
	}
	result, e := session.CallTool(ctx, &mcp.CallToolParams{Name: "tenant_self_service_capabilities", Arguments: map[string]any{}})
	if e != nil {
		return receipt{}, errors.New("agent authorized read failed")
	}
	value, e := capability(result)
	if e != nil {
		return receipt{}, e
	}
	if value["tenantRef"] != b.ActiveOrganization {
		return receipt{}, errors.New("active tool organization differs")
	}
	out := receipt{Tools: names, ReadTool: "tenant_self_service_capabilities", ReadStatus: "succeeded", OrganizationMatched: true, AuditRefs: []string{}}
	if b.TestAgent != "" {
		if b.ActiveOrganization != "re8ch" || !validTestAgent(b.TestAgent) {
			return receipt{}, errors.New("invalid test guest scope")
		}
		if err := checkGitHub(ctx, b); err != nil {
			return receipt{}, err
		}
		if b.Assignment {
			out.AssignmentCommentID = assignmentComment
		}
		if err := inspectMailbox(ctx, session, names, b.User, func(ref string) error {
			if b.Challenge == "" && !b.Assignment {
				return nil
			}
			proof, err := verifyChallenge(ctx, session, ref, b)
			out.MailProof = proof
			return err
		}); err != nil {
			return receipt{}, err
		}
		out.SharedTools = "mail_query+fetch_issue"
	}
	for _, key := range []string{"auditRef", "operationId"} {
		if v, ok := value[key].(string); ok && len(v) < 256 {
			out.AuditRefs = append(out.AuditRefs, v)
		}
	}
	// Exercise a modified signature with the official SDK. No read result is trusted.
	parts := strings.Split(token, ".")
	if parts[2] == "" {
		return receipt{}, errors.New("signature denial probe unavailable")
	}
	if parts[2][0] == 'A' {
		parts[2] = "B" + parts[2][1:]
	} else {
		parts[2] = "A" + parts[2][1:]
	}
	denied := &authTransport{Base: base, Token: strings.Join(parts, "."), Organization: b.ActiveOrganization, Endpoint: upstream}
	negative, negativeErr := connect(ctx, denied)
	if negativeErr == nil {
		_, negativeErr = negative.ListTools(ctx, nil)
		negative.Close()
	}
	if negativeErr == nil || !denied.Denied.Load() {
		return receipt{}, errors.New("upstream did not prove invalid-signature rejection")
	}
	out.NegativeAuthRejected = true
	return out, nil
}

func main() {
	b := binding{}
	var endpointFile string
	flag.StringVar(&b.File, "session-file", "/root/.re8ch/session.json", "private sealed session file")
	flag.StringVar(&b.User, "user-id", "", "expected canonical agent user UUID")
	flag.StringVar(&b.Runtime, "runtime-uid", "", "expected canonical runtime UUID")
	flag.StringVar(&b.CustodyOrganization, "custody-organization", "re8ch", "reviewed runtime owner organization")
	flag.StringVar(&b.ActiveOrganization, "active-organization", "admin", "reviewed active tool organization")
	flag.StringVar(&endpointFile, "endpoint-file", "", "private native tools resolution metadata (restricted Sandbox)")
	flag.StringVar(&b.TestAgent, "test-agent", "", "dedicated tenant collaboration role")
	flag.StringVar(&b.Challenge, "mail-challenge", "", "optional dedicated HC challenge identifier")
	flag.BoolVar(&b.Assignment, "assignment-hc352", false, "verify the fixed assignment and prior unread challenge")
	flag.Parse()
	if b.Assignment && (!validTestAgent(b.TestAgent) || b.ActiveOrganization != "re8ch" || b.Challenge != "") {
		fmt.Fprintln(os.Stderr, "invalid assignment scope")
		os.Exit(2)
	}
	if b.Challenge != "" && (!validTestAgent(b.TestAgent) || !challengePattern.MatchString(b.Challenge)) {
		fmt.Fprintln(os.Stderr, "invalid challenge scope")
		os.Exit(2)
	}
	if flag.NArg() != 0 {
		fmt.Fprintln(os.Stderr, "unrecognized probe arguments")
		os.Exit(2)
	}
	ctx, cancel := context.WithTimeout(context.Background(), 120*time.Second)
	defer cancel()
	transport := &http.Transport{TLSClientConfig: &tls.Config{MinVersion: tls.VersionTLS12}, ForceAttemptHTTP2: true}
	defer transport.CloseIdleConnections()
	var base http.RoundTripper = transport
	if endpointFile != "" {
		controlled := &endpointTransport{File: endpointFile, Base: transport}
		transport.TLSClientConfig.ServerName = toolsHost
		transport.DialContext = controlled.dial
		transport.ForceAttemptHTTP2 = false
		transport.DisableKeepAlives = true
		base = controlled
	}
	result, e := verify(ctx, b, endpoint, base)
	if e != nil {
		fmt.Fprintln(os.Stderr, e.Error())
		os.Exit(1)
	}
	if json.NewEncoder(os.Stdout).Encode(result) != nil {
		os.Exit(1)
	}
}
