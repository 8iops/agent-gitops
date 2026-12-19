package main

import (
	"encoding/json"
	"os"
	"path/filepath"
	"strings"
	"testing"
	"time"
)

func TestManagedPlacement(t *testing.T) {
	now := time.Now().UTC()
	g, r := fixture()
	g.AgentRef = "centurion-aurora"
	r.AgentRef = g.AgentRef
	b := adminBinding{"cccccccc-cccc-cccc-cccc-cccccccccccc", "1", strings.Repeat("d", 64), 1}
	a := adminGrant{g, b, "sealed", "admin", "dddddddd-dddd-dddd-dddd-dddddddddddd", now, g.Cutoff, g.Cutoff, g.Cutoff, true, true}
	q := adminRequest{r, b}
	if !validAdmin(a, q, now) || validate(g, r, now) == nil {
		t.Fatal("scope mismatch")
	}
	for _, change := range []func(*adminGrant){
		func(v *adminGrant) { v.TenantOnly = true },
		func(v *adminGrant) { v.ManagedAdmin.Version++ },
		func(v *adminGrant) { v.OwnerID = v.UserID },
		func(v *adminGrant) { v.PreviousSessionsClosed = false },
		func(v *adminGrant) { v.ExclusiveOwner = false },
		func(v *adminGrant) { v.StateOfSession = "revoking" },
		func(v *adminGrant) { v.SessionExpiresAt = now },
		func(v *adminGrant) { v.IssuedAt = now.Add(-25 * time.Hour) },
		func(v *adminGrant) { v.LeaseUntil = now },
		func(v *adminGrant) { v.SandboxID = strings.Repeat("e", 32) },
	} {
		v := a
		change(&v)
		if validAdmin(v, q, now) {
			t.Fatal("accepted invalid authority")
		}
	}
	root := t.TempDir()
	for name, value := range map[string]any{".town-admin-authority.json": a, "admin-request.json": q} {
		raw, err := json.Marshal(value)
		if err != nil {
			t.Fatal(err)
		}
		if err = os.WriteFile(filepath.Join(root, name), raw, 0600); err != nil {
			t.Fatal(err)
		}
	}
	old := installationProfile
	defer func() { installationProfile = old }()
	for _, profile := range []string{"", "managed-admin", "unknown"} {
		installationProfile = profile
		if _, err := loadApproval(root, root, now); (err == nil) != (profile == "managed-admin") {
			t.Fatal(profile, err)
		}
	}
}
