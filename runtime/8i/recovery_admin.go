//go:build linux || darwin

package eighti

import "time"

// Join the authenticated Identity decision to the independent owner and
// custody receipts. No bearer or credential belongs in these records.
type AdminRecoveryProof struct {
	Authorized, OwnerVerified, KnownSessionsClosed                      bool
	UserID, RuntimeUID, ProviderSandboxID, OrganizationRef              string
	PrivilegedOrganizationRef, Role, SessionID, AuthorizationID         string
	OwnerID, State, PreviousAuthorizationID                             string
	RuntimeGeneration, Version, FencedThroughVersion                    int64
	IssuedAt, ObservedAt, ExpiresAt, GrantExpiresAt, StandingGrantUntil time.Time
}

func (p *AdminRecoveryProof) matches(t ManagedTarget, a ManagedAuthority, now time.Time) bool {
	if p == nil || !p.Authorized || !p.OwnerVerified || p.OwnerID == "" || p.OwnerID == t.Subject || p.State != "sealed" || p.Version <= 0 {
		return false
	}
	if t.Generation > 1 && (!p.KnownSessionsClosed || p.FencedThroughVersion < 1 || p.PreviousAuthorizationID == "" || p.PreviousAuthorizationID == p.AuthorizationID) {
		return false
	}
	return p.Role == "admin" && p.PrivilegedOrganizationRef == "admin" && t.Tenant != "admin" && p.OrganizationRef == t.Tenant &&
		p.UserID == t.Subject && p.RuntimeUID == t.RuntimeUID && p.ProviderSandboxID == t.Sandbox &&
		p.SessionID == a.SessionID && p.AuthorizationID == a.AuthorizationID &&
		!p.IssuedAt.IsZero() && !p.IssuedAt.After(p.ObservedAt) && !p.ObservedAt.After(now) && now.Sub(p.ObservedAt) <= 90*time.Second &&
		p.GrantExpiresAt.Equal(p.StandingGrantUntil) && !p.StandingGrantUntil.After(p.IssuedAt.Add(24*time.Hour)) &&
		!p.ExpiresAt.After(p.StandingGrantUntil) && !a.GrantUntil.After(p.StandingGrantUntil) && !a.SessionUntil.After(p.ExpiresAt)
}

type AdminRecoveryEvidence RecoveryEvidence

func (e AdminRecoveryEvidence) Check(now time.Time) string {
	return RecoveryEvidence(e).check(now, true)
}

type AdminRecoveryExercise RecoveryExercise

func (r AdminRecoveryExercise) Check(now time.Time) string {
	return RecoveryExercise(r).check(now, true)
}
