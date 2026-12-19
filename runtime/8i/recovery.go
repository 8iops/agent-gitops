//go:build linux || darwin

package eighti

import (
	"encoding/json"
	"time"
)

type RecoveryBeat struct {
	Target                            ManagedTarget
	BootID, SessionID, Proof          string
	Sequence                          int64
	ProbedAt, ReceivedAt, DirectoryAt time.Time
}

// RecoveryEvidence is a private join by the customer projector. Never accept it
// as authority from a worker, a task envelope or the public API.
type RecoveryEvidence struct {
	Target    ManagedTarget
	Inventory struct {
		Target               ManagedTarget
		State, BootID        string
		Restricted           bool
		ObservedAt, BootedAt time.Time
	}
	Fence struct {
		Target                    ManagedTarget
		PreviousGeneration        int64
		PreviousDenied, Exclusive bool
		Until                     time.Time
	}
	Guest struct {
		Target                                    ManagedTarget
		BootID, AuthorizationID, SessionID, Model string
		Installed, OwnSession, TenantOnly         bool
		NetworkUntil                              time.Time
	}
	Beats     []RecoveryBeat
	Worker    Principal
	Authority ManagedAuthority
	Turn      struct {
		Target                                                        ManagedTarget
		BootID, SessionID, AuthorizationID, EventID, Model, RequestID string
		Autonomous, GatewaySucceeded, OutputVerified                  bool
		StartedAt, InferredAt, CompletedAt                            time.Time
		Receipt                                                       json.RawMessage
	}
}

func (e RecoveryEvidence) Check(now time.Time) string {
	t, i, f, g, a, x := e.Target, e.Inventory, e.Fence, e.Guest, e.Authority, e.Turn
	fresh := func(at time.Time) bool { return !at.After(now) && now.Sub(at) <= 90*time.Second }
	if !tenantName.MatchString(t.Tenant) || t.Subject == "" || t.Agent == "" || t.RuntimeUID == "" || t.Sandbox == "" || t.Generation < 1 || i.Target != t || !fresh(i.ObservedAt) {
		return "refresh-inventory"
	}
	switch i.State {
	case "paused":
		return "inspect-resume"
	case "running":
	default:
		return "inspect-provider"
	}
	if !i.Restricted || i.BootID == "" || i.BootedAt.IsZero() || i.BootedAt.After(i.ObservedAt) {
		return "verify-guest-boot"
	}
	if f.Target != t || !f.Exclusive || !f.PreviousDenied || f.PreviousGeneration < 0 || f.PreviousGeneration != t.Generation-1 || !f.Until.After(now) {
		return "fence-previous-owner"
	}
	if g.Target != t || g.BootID != i.BootID || !g.Installed {
		return "verify-installation"
	}
	if !g.TenantOnly || !g.OwnSession || g.SessionID == "" || g.AuthorizationID == "" || g.SessionID != a.SessionID || g.AuthorizationID != a.AuthorizationID || a.Live != t || a.Grant != t || !a.GrantUntil.After(now) || !a.SessionUntil.After(now) {
		return "verify-tenant-session"
	}
	if g.Model == "" || !g.NetworkUntil.After(now) || !a.ModelUntil.After(now) || !a.BudgetUntil.After(now) {
		return "verify-model-and-budget"
	}
	if len(e.Beats) != 2 {
		return "verify-guest-heartbeats"
	}
	for j, b := range e.Beats {
		if b.Target != t || b.BootID != i.BootID || b.SessionID != g.SessionID || b.Sequence < 1 || b.Proof != "thread/loaded/list" || b.ProbedAt.Before(i.BootedAt) || !fresh(b.ProbedAt) || b.ReceivedAt.Before(b.ProbedAt) || b.DirectoryAt.Before(b.ReceivedAt) || b.DirectoryAt.After(now) {
			return "verify-guest-heartbeats"
		}
		if j > 0 {
			prev := e.Beats[j-1]
			if b.Sequence <= prev.Sequence || !b.ProbedAt.After(prev.ProbedAt) || !b.ReceivedAt.After(prev.ReceivedAt) || !b.DirectoryAt.After(prev.DirectoryAt) {
				return "verify-guest-heartbeats"
			}
		}
	}
	if x.Target != t || x.BootID != i.BootID || x.AuthorizationID != g.AuthorizationID || x.SessionID != g.SessionID || !x.Autonomous || x.EventID == "" || x.EventID != a.Envelope.ID || a.ClaimRevision < 1 || a.Envelope.Task == "" || x.StartedAt.Before(i.BootedAt) || x.StartedAt.After(now) {
		return "verify-autonomous-claim"
	}
	// Evaluate admission at original submission, not by claiming the task again.
	p := e.Worker
	deadline, ok := a.admit(p, ManagedEvent{"submit", a.Channel, a.Envelope.Task, a.ClaimRevision, a.Envelope}, x.StartedAt)
	if !ok {
		return "verify-autonomous-claim"
	}
	if x.Model != g.Model || x.RequestID == "" || !x.GatewaySucceeded || x.InferredAt.Before(x.StartedAt) || x.InferredAt.After(now) || !x.InferredAt.Before(deadline) {
		return "verify-litellm-call"
	}
	var r struct{ State string }
	if !x.OutputVerified || x.CompletedAt.Before(x.InferredAt) || x.CompletedAt.After(now) || !x.CompletedAt.Before(deadline) || !managedReceipt(x.Receipt, a) || json.Unmarshal(x.Receipt, &r) != nil || r.State != "completed" {
		return "verify-task-result"
	}
	return "pilot-evidence-complete"
}

// RecoveryExercise joins a previously verified pilot snapshot with a fresh one.
// OfflineAt comes from the directory. Renewal and deduplication are independent
// observations by the session owner and durable task ledger.
type RecoveryExercise struct {
	Before, After                         RecoveryEvidence
	BeforeCheckedAt, OfflineAt, RenewedAt time.Time
	Unattended, UniqueResults             bool
}

func (r RecoveryExercise) Check(now time.Time) string {
	b, a := r.Before, r.After
	if r.BeforeCheckedAt.IsZero() || b.Check(r.BeforeCheckedAt) != "pilot-evidence-complete" {
		return "verify-baseline"
	}
	if step := a.Check(now); step != "pilot-evidence-complete" {
		return step
	}
	if a.Target.Tenant != b.Target.Tenant || a.Target.Agent != b.Target.Agent || a.Target.Subject != b.Target.Subject || a.Target.Generation < b.Target.Generation || a.Target.Generation == b.Target.Generation && a.Target != b.Target {
		return "verify-owner-continuity"
	}
	if !r.Unattended || !r.OfflineAt.After(r.BeforeCheckedAt) || !a.Inventory.BootedAt.After(r.OfflineAt) || b.Inventory.BootID == a.Inventory.BootID {
		return "verify-restart"
	}
	if !r.RenewedAt.After(a.Inventory.BootedAt) || r.RenewedAt.After(a.Beats[0].ProbedAt) || !a.Authority.SessionUntil.After(b.Authority.SessionUntil) {
		return "verify-renewal"
	}
	if !r.UniqueResults || b.Turn.EventID == a.Turn.EventID || b.Turn.RequestID == a.Turn.RequestID {
		return "verify-distinct-results"
	}
	return "exercise-evidence-complete"
}
