package main

import (
	"path/filepath"
	"regexp"
	"time"
)

// Set only at link time. A task or CLI argument cannot select admin mode.
var installationProfile string

type adminBinding struct {
	AuthorizationID, RuntimeGeneration, PlanHash string
	Version                                      int64
}
type adminGrant struct {
	grant
	ManagedAdmin                                           adminBinding
	StateOfSession, PrivilegedOrganizationRef, OwnerID     string
	IssuedAt, GrantExpiresAt, SessionExpiresAt, LeaseUntil time.Time
	PreviousSessionsClosed, ExclusiveOwner                 bool
}
type adminRequest struct {
	request
	ManagedAdmin adminBinding
}
type approval struct {
	Grant   adminGrant
	Request adminRequest
}

func loadApproval(base, stage string, now time.Time) (approval, error) {
	var a approval
	g, r := &a.Grant, &a.Request
	deny := func() (approval, error) { return approval{}, rejected }
	switch installationProfile {
	case "":
		if read(filepath.Join(base, ".town-authority.json"), &g.grant) != nil || read(filepath.Join(stage, "request.json"), &r.request) != nil || validate(g.grant, r.request, now) != nil {
			return deny()
		}
	case "managed-admin":
		if read(filepath.Join(base, ".town-admin-authority.json"), g) != nil || read(filepath.Join(stage, "admin-request.json"), r) != nil || !validAdmin(*g, *r, now) {
			return deny()
		}
	default:
		return deny()
	}
	// Normalize offsets so rereading the same RFC3339 lease cannot change
	// time.Location pointer identity during the final equality check.
	for _, stamp := range []*time.Time{&g.Cutoff, &r.Cutoff, &g.IssuedAt, &g.GrantExpiresAt, &g.SessionExpiresAt, &g.LeaseUntil} {
		*stamp = stamp.UTC()
	}
	return a, nil
}

func validAdmin(g adminGrant, r adminRequest, now time.Time) bool {
	b := g.ManagedAdmin
	return g.AgentRef == "centurion-aurora" && !g.TenantOnly &&
		validTarget(g.grant, r.request, now) && g.StateOfSession == "sealed" && g.PrivilegedOrganizationRef == "admin" &&
		uuid.MatchString(g.OwnerID) && g.OwnerID != g.UserID && g.PreviousSessionsClosed && g.ExclusiveOwner &&
		b == r.ManagedAdmin && uuid.MatchString(b.AuthorizationID) && b.Version > 0 &&
		regexp.MustCompile("^[1-9][0-9]{0,18}$").MatchString(b.RuntimeGeneration) &&
		regexp.MustCompile("^[0-9a-f]{64}$").MatchString(b.PlanHash) &&
		!g.IssuedAt.IsZero() && !g.IssuedAt.After(now) && !g.GrantExpiresAt.After(g.IssuedAt.Add(24*time.Hour)) &&
		!g.SessionExpiresAt.After(g.GrantExpiresAt) && !g.LeaseUntil.After(g.SessionExpiresAt) && !r.Cutoff.After(g.LeaseUntil)
}
