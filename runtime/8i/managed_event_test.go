package eighti

import (
	"context"
	"crypto/sha256"
	"encoding/json"
	"fmt"
	"net/http/httptest"
	"strings"
	"testing"
	"time"
)

type managedFixture struct {
	p     Principal
	a     ManagedAuthority
	calls int
}

func (f *managedFixture) Authenticate(context.Context, string) (Principal, error) { return f.p, nil }
func (f *managedFixture) Resolve(_ context.Context, tenant, channel, task string) (ManagedAuthority, error) {
	if tenant != f.a.Grant.Tenant || channel != f.a.Channel || task != f.a.Envelope.Task {
		return ManagedAuthority{}, fmt.Errorf("missing")
	}
	return f.a, nil
}
func (f *managedFixture) Execute(ctx context.Context, a ManagedAuthority, action string, d time.Time) (json.RawMessage, error) {
	if limit, ok := ctx.Deadline(); !ok || limit != d || a != f.a {
		return nil, fmt.Errorf("unexpected grant")
	}
	f.calls++
	return json.RawMessage(`{"state":"ok"}`), nil
}
func TestManagedEventAdmission(t *testing.T) {
	for _, agent := range []string{"alpha", "beta", "gamma"} {
		t.Run(agent, func(t *testing.T) {
			t.Parallel()
			now := time.Now()
			until := now.Add(10 * time.Minute)
			target := ManagedTarget{"tenant", agent, "user-" + agent, "runtime-" + agent, "sandbox-" + agent, 1}
			task := "guest-" + agent
			updated := "2026-01-01T00:00:00Z"
			digest := sha256.Sum256([]byte(agent + "\x1f" + task + "\x1f" + updated))
			e := ManagedEnvelope{fmt.Sprintf("codex-%x", digest[:20]), "example/product", strings.Repeat("a", 40), "https://github.com/example/product/issues/7#issuecomment-1", "test", "test", task}
			a := ManagedAuthority{Grant: target, Live: target, Claim: target, Channel: agent, WorkerSubject: "pump-" + agent, ClaimedBy: agent, SourceUpdatedAt: updated, AuthorizationID: "grant", SessionID: "session", ClaimRevision: 2, Envelope: e, LeaseUntil: until, GrantUntil: until, SessionUntil: until, ModelUntil: until, BudgetUntil: now.Add(time.Minute)}
			p := Principal{Subject: a.WorkerSubject, Organization: "tenant", Role: "operator"}
			in := ManagedEvent{"submit", agent, task, 2, e}
			if d, ok := a.admit(p, in, now); !ok || d != a.BudgetUntil {
				t.Fatal("wrong budget cap")
			}
			f := &managedFixture{}
			h := ManagedEventHandler(f, f)
			check := func(p Principal, a ManagedAuthority, in ManagedEvent, status int) {
				t.Helper()
				f.a = a
				f.p = p
				f.calls = 0
				b, _ := json.Marshal(in)
				r := httptest.NewRequest("POST", "/internal/managed-agent-event", strings.NewReader(string(b)))
				r.Header.Set("Authorization", "Bearer fixture")
				w := httptest.NewRecorder()
				h.ServeHTTP(w, r)
				if w.Code != status || (f.calls == 1) != (status == 200) {
					t.Fatalf("status=%d calls=%d want %d", w.Code, f.calls, status)
				}
			}
			check(p, a, in, 200)
			for _, alter := range []func(*ManagedAuthority){
				func(x *ManagedAuthority) { x.Live.Sandbox = "other" },
				func(x *ManagedAuthority) { x.Claim.Generation++ },
				func(x *ManagedAuthority) { x.Claim.Subject = "other" },
				func(x *ManagedAuthority) { x.AuthorizationID = "" },
				func(x *ManagedAuthority) { x.ClaimedBy = "other" },
				func(x *ManagedAuthority) { x.SourceUpdatedAt = "later" },
				func(x *ManagedAuthority) { x.ClaimRevision++ },
				func(x *ManagedAuthority) { x.GrantUntil = now },
				func(x *ManagedAuthority) { x.SessionUntil = now },
				func(x *ManagedAuthority) { x.LeaseUntil = now },
				func(x *ManagedAuthority) { x.ModelUntil = now },
				func(x *ManagedAuthority) { x.BudgetUntil = time.Time{} },
			} {
				bad := a
				alter(&bad)
				check(p, bad, in, 403)
			}
			badP := p
			badP.Organization = "other"
			check(badP, a, in, 403)
			badP = p
			badP.Subject = "another"
			check(badP, a, in, 403)
			badIn := in
			badIn.Envelope.Context = "altered"
			check(p, a, badIn, 403)
			badIn = in
			badIn.Channel = "another"
			check(p, a, badIn, 403)
			a.BudgetUntil = now
			in.Action = "result"
			check(p, a, in, 200)
			in.Action = "status"
			check(p, a, in, 200)
			in.Action = "other"
			check(p, a, in, 403)
		})
	}
}
