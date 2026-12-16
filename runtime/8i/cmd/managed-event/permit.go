//go:build linux || darwin

package main

import (
	"bytes"
	"context"
	"encoding/json"
	"errors"
	"io"
	"net"
	"net/http"
	"os"
	"syscall"
	"time"

	eighti "github.com/8iops/agent-gitops/runtime/8i"
)

const permitPath = "/identity/rest/v1/rpc/tenant_agent_session_permit"

var denied = errors.New("live tenant Agent authorization unavailable")

// Only the trusted installation provider can authenticate to the Identity RPC.
// Never forward an event bearer or accept a destination from a task.
type guardedBackend struct {
	eighti.ManagedBackend
	socket string
}

type query struct {
	ID      string `json:"p_id"`
	Subject string `json:"p_subject"`
	Runtime string `json:"p_runtime"`
	Sandbox string `json:"p_sandbox"`
	Tenant  string `json:"p_tenant"`
}

type permit struct {
	AuthorizationID string    `json:"authorizationId"`
	UserID          string    `json:"userId"`
	RuntimeUID      string    `json:"runtimeUID"`
	Sandbox         string    `json:"providerSandboxId"`
	Tenant          string    `json:"organizationRef"`
	Purpose         string    `json:"purpose"`
	Until           time.Time `json:"standingGrantUntil"`
	Expires         time.Time `json:"expiresAt"`
}

func (p permit) allows(q query, deadline time.Time) bool {
	return p.Purpose == "tenant-agent" && q.ID != "" && q.Subject != "" && q.Runtime != "" && q.Sandbox != "" && q.Tenant != "" &&
		p.AuthorizationID == q.ID && p.UserID == q.Subject && p.RuntimeUID == q.Runtime && p.Sandbox == q.Sandbox && p.Tenant == q.Tenant &&
		!p.Expires.After(p.Until) && !deadline.After(p.Expires) && time.Now().Before(deadline)
}

func privateSocket(path string) bool {
	i, err := os.Lstat(path)
	return err == nil && i.Mode()&os.ModeSocket != 0 && i.Mode().Perm() == 0600 && i.Sys().(*syscall.Stat_t).Uid == uint32(os.Geteuid())
}

func (b guardedBackend) check(ctx context.Context, a eighti.ManagedAuthority, deadline time.Time) bool {
	t := a.Grant
	q := query{a.AuthorizationID, t.Subject, t.RuntimeUID, t.Sandbox, t.Tenant}
	body, err := json.Marshal(q)
	if err != nil || !privateSocket(b.socket) {
		return false
	}
	ctx, cancel := context.WithTimeout(ctx, 4*time.Second)
	defer cancel()
	req, err := http.NewRequestWithContext(ctx, http.MethodPost, "http://provider"+permitPath, bytes.NewReader(body))
	if err != nil {
		return false
	}
	req.Header.Set("Content-Type", "application/json")
	tr := &http.Transport{DisableKeepAlives: true, DialContext: func(ctx context.Context, _, _ string) (net.Conn, error) {
		return (&net.Dialer{}).DialContext(ctx, "unix", b.socket)
	}}
	res, err := tr.RoundTrip(req)
	if err != nil {
		return false
	}
	defer res.Body.Close()
	if res.StatusCode != http.StatusOK {
		return false
	}
	data, err := io.ReadAll(io.LimitReader(res.Body, 4097))
	var p permit
	return err == nil && len(data) <= 4096 && json.Unmarshal(data, &p) == nil && p.allows(q, deadline)
}

func (b guardedBackend) Execute(ctx context.Context, a eighti.ManagedAuthority, action string, deadline time.Time) (json.RawMessage, error) {
	if !b.check(ctx, a, deadline) {
		return nil, denied
	}
	result, err := b.ManagedBackend.Execute(ctx, a, action, deadline)
	if err != nil {
		return nil, err
	}
	// A revoked owner must not receive data from a request already in flight.
	if !b.check(ctx, a, deadline) {
		return nil, denied
	}
	return result, nil
}
