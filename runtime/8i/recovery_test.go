//go:build linux || darwin

package eighti

import (
	"crypto/sha256"
	"encoding/json"
	"fmt"
	"strings"
	"testing"
	"time"
)

func recoverySample(now time.Time) RecoveryEvidence {
	var e RecoveryEvidence
	t := ManagedTarget{"tenant", "pilot", "user", "runtime", "sandbox", 2}
	until := now.Add(time.Minute)
	e.Target = t
	i, f, g, x := &e.Inventory, &e.Fence, &e.Guest, &e.Turn
	i.Target = t
	i.State = "running"
	i.Restricted = true
	i.BootID = "boot"
	i.ObservedAt = now
	i.BootedAt = now.Add(-time.Minute)
	f.Target = t
	f.PreviousGeneration = 1
	f.Exclusive = true
	f.PreviousDenied = true
	f.Until = until
	g.Target = t
	g.BootID = "boot"
	g.Installed = true
	g.OwnSession = true
	g.TenantOnly = true
	g.SessionID = "session"
	g.AuthorizationID = "grant"
	g.Model = "model"
	g.NetworkUntil = until
	e.Beats = make([]RecoveryBeat, 2)
	for j := range e.Beats {
		b := &e.Beats[j]
		b.Target = t
		b.BootID = "boot"
		b.SessionID = "session"
		b.Proof = "thread/loaded/list"
		b.Sequence = int64(j + 1)
		b.ProbedAt = now.Add(time.Duration(j-2) * 10 * time.Second)
		b.ReceivedAt = b.ProbedAt.Add(time.Second)
		b.DirectoryAt = b.ReceivedAt
	}
	updated := now.Add(-time.Minute).Format(time.RFC3339)
	digest := sha256.Sum256([]byte("pilot\x1fjob\x1f" + updated))
	env := ManagedEnvelope{fmt.Sprintf("codex-%x", digest[:20]), "example/product", strings.Repeat("a", 40), "https://github.com/example/product/issues/7", "test", "test", "job"}
	e.Worker = Principal{"worker", "tenant", "operator"}
	e.Authority = ManagedAuthority{Grant: t, Live: t, Claim: t, Channel: t.Agent, WorkerSubject: "worker", ClaimedBy: t.Agent, SourceUpdatedAt: updated, AuthorizationID: "grant", SessionID: "session", ClaimRevision: 1, Envelope: env, LeaseUntil: until, GrantUntil: until, SessionUntil: until, ModelUntil: until, BudgetUntil: until}
	x.Target = t
	x.BootID = "boot"
	x.AuthorizationID = "grant"
	x.SessionID = "session"
	x.EventID = env.ID
	x.Model = g.Model
	x.RequestID = "request"
	x.Autonomous = true
	x.GatewaySucceeded = true
	x.OutputVerified = true
	x.StartedAt = now.Add(-8 * time.Second)
	x.InferredAt = now.Add(-6 * time.Second)
	x.CompletedAt = now.Add(-time.Second)
	raw, _ := json.Marshal(env)
	x.Receipt, _ = json.Marshal(map[string]any{"state": "completed", "eventId": env.ID, "sourceRevision": env.Commit, "runtimeUID": "runtime", "taskRef": "job", "claimRevision": 1, "authorizationId": "grant", "eventSHA": fmt.Sprintf("%x", sha256.Sum256([]byte(env.ID))), "envelopeSHA": fmt.Sprintf("%x", sha256.Sum256(raw))})
	return e
}

func TestRecoveryEvidence(t *testing.T) {
	now := time.Now()
	if step := recoverySample(now).Check(now); step != "pilot-evidence-complete" {
		t.Fatal(step)
	}
	for _, c := range []struct {
		want   string
		change func(*RecoveryEvidence)
	}{
		{"refresh-inventory", func(e *RecoveryEvidence) { e.Inventory.Target.Sandbox = "other" }},
		{"inspect-resume", func(e *RecoveryEvidence) { e.Inventory.State = "paused" }},
		{"verify-guest-boot", func(e *RecoveryEvidence) { e.Inventory.Restricted = false }},
		{"fence-previous-owner", func(e *RecoveryEvidence) { e.Fence.PreviousDenied = false }},
		{"verify-installation", func(e *RecoveryEvidence) { e.Guest.Installed = false }},
		{"verify-tenant-session", func(e *RecoveryEvidence) { e.Guest.TenantOnly = false }},
		{"verify-model-and-budget", func(e *RecoveryEvidence) { e.Authority.BudgetUntil = now }},
		{"verify-guest-heartbeats", func(e *RecoveryEvidence) { e.Beats[1] = e.Beats[0] }},
		{"verify-guest-heartbeats", func(e *RecoveryEvidence) { e.Beats[0].BootID = "old" }},
		{"verify-guest-heartbeats", func(e *RecoveryEvidence) { e.Beats[0].Proof = "queue-ready" }},
		{"verify-guest-heartbeats", func(e *RecoveryEvidence) { e.Beats[0].DirectoryAt = now.Add(time.Minute) }},
		{"verify-autonomous-claim", func(e *RecoveryEvidence) { e.Authority.Claim.Generation-- }},
		{"verify-autonomous-claim", func(e *RecoveryEvidence) { e.Turn.Autonomous = false }},
		{"verify-autonomous-claim", func(e *RecoveryEvidence) { e.Worker.Role = "viewer" }},
		{"verify-litellm-call", func(e *RecoveryEvidence) { e.Turn.GatewaySucceeded = false }},
		{"verify-task-result", func(e *RecoveryEvidence) {
			e.Turn.Receipt = []byte(strings.Replace(string(e.Turn.Receipt), "completed", "accepted", 1))
		}},
		{"verify-task-result", func(e *RecoveryEvidence) { e.Turn.OutputVerified = false }},
	} {
		e := recoverySample(now)
		c.change(&e)
		if got := e.Check(now); got != c.want {
			t.Errorf("got %s want %s", got, c.want)
		}
	}
}

func TestRecoveryExercise(t *testing.T) {
	now := time.Now()
	prev := now.Add(-5 * time.Minute)
	r := RecoveryExercise{Before: recoverySample(prev), After: recoverySample(now), BeforeCheckedAt: prev, OfflineAt: prev.Add(time.Second), RenewedAt: now.Add(-30 * time.Second), Unattended: true, UniqueResults: true}
	if r.Check(now) != "verify-restart" {
		t.Fatal("same boot")
	}
	b := &r.Before
	b.Inventory.BootID = "prior"
	b.Guest.BootID = "prior"
	b.Turn.BootID = "prior"
	for j := range b.Beats {
		b.Beats[j].BootID = "prior"
	}
	if r.Check(now) != "verify-distinct-results" {
		t.Fatal("replayed gateway result")
	}
	b.Turn.RequestID = "previous"
	if step := r.Check(now); step != "exercise-evidence-complete" {
		t.Fatal(step)
	}
	r.RenewedAt = prev
	if r.Check(now) != "verify-renewal" {
		t.Fatal("stale renewal")
	}
}
