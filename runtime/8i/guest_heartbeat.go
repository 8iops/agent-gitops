//go:build linux || darwin

package eighti

import (
	"context"
	"crypto/sha256"
	"encoding/json"
	"errors"
	"fmt"
	"regexp"
	"time"
)

// GuestHeartbeatProvider is provisioned for one subject. Inspect reads the
// root-private file and independently resolves current launcher, sealed grant
// and live inventory. Reserve must compare the same binding under the provider
// lease and durably advance both sequence and observed time before publication.
// Hold that lease through RPC. Never construct this adapter from API input.
type GuestHeartbeatProvider interface {
	Inspect(context.Context) (RecoveryEvidence, string, []byte, error)
	Reserve(context.Context, RecoveryEvidence, string, int64, time.Time) error
	RPC(context.Context, string, map[string]any) error
}

var launchUUID = regexp.MustCompile("^[0-9a-f]{8}-[0-9a-f]{4}-4[0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$")
var invalidHeartbeat = errors.New("managed guest heartbeat unavailable")

func PublishGuestHeartbeat(ctx context.Context, p GuestHeartbeatProvider) error {
	e, launch, raw, err := p.Inspect(ctx)
	if err != nil || len(raw) > 8192 || !launchUUID.MatchString(launch) {
		return invalidHeartbeat
	}
	now := time.Now().UTC()
	// Reuse recovery prerequisites without requiring a task or past beats.
	if e.checkGuest(now, e.Admin != nil) != "" || now.Sub(e.Inventory.ObservedAt) > 15*time.Second {
		return invalidHeartbeat
	}
	var s struct {
		AgentRef, RuntimeUID, Model, State, AppServerProof string
		ObservedAt                                         time.Time
		Children                                           map[string]struct {
			PID     int
			Running bool
		}
		Heartbeat struct {
			LaunchID, SessionIdSHA256, GrantSHA256 string
			Sequence                               int64
		}
	}
	if json.Unmarshal(raw, &s) != nil {
		return invalidHeartbeat
	}
	h, t, g := s.Heartbeat, e.Target, e.Guest
	digest := func(v string) string { return fmt.Sprintf("%x", sha256.Sum256([]byte(v))) }
	if s.AgentRef != t.Agent || s.RuntimeUID != t.RuntimeUID || s.Model != g.Model || s.State != "listening" || s.AppServerProof != "thread/loaded/list" ||
		s.ObservedAt.Before(e.Inventory.BootedAt) || s.ObservedAt.After(now) || now.Sub(s.ObservedAt) > 15*time.Second ||
		h.LaunchID != launch || h.Sequence < 1 || h.SessionIdSHA256 != digest(g.SessionID) || h.GrantSHA256 != digest(g.AuthorizationID) || len(s.Children) != 3 {
		return invalidHeartbeat
	}
	for _, name := range []string{"mcp_proxy.py", "model_relay.py", "isolated_runtime.py"} {
		child := s.Children[name]
		if child.PID < 1 || !child.Running {
			return invalidHeartbeat
		}
	}
	if p.Reserve(ctx, e, launch, h.Sequence, s.ObservedAt) != nil {
		return invalidHeartbeat
	}
	return p.RPC(ctx, "record_agent_heartbeat", map[string]any{
		"p_agent_ref": t.Agent, "p_event_id": fmt.Sprintf("guest-%s-%d", launch, h.Sequence),
		"p_reported_state": "idle", "p_activity_category": "none", "p_sandbox_state": "running",
		"p_observed_at": s.ObservedAt, "p_public_status_url": nil, "p_public_work_url": nil,
	})
}
