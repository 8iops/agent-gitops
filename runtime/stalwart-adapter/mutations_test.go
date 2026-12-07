package stalwart

import (
	"context"
	"encoding/json"
	"errors"
	"net/http"
	"sync"
	"testing"
	"time"
)

// This in-memory journal is fixture-only. Production must persist Claim before
// releasing authority and must not reissue claims after process restart.
type fixtureJournal struct {
	mu      sync.Mutex
	plans   map[string]Plan
	claimed map[string]bool
	states  []string
}

func newJournal() *fixtureJournal {
	return &fixtureJournal{plans: map[string]Plan{}, claimed: map[string]bool{}}
}
func (j *fixtureJournal) Save(ctx context.Context, p Plan) error {
	j.mu.Lock()
	defer j.mu.Unlock()
	if _, exists := j.plans[p.Hash]; exists {
		return errors.New("exists")
	}
	j.plans[p.Hash] = p
	return nil
}
func (j *fixtureJournal) Claim(ctx context.Context, hash, key, tenant, subject string) (Plan, error) {
	j.mu.Lock()
	defer j.mu.Unlock()
	p, ok := j.plans[hash]
	if !ok || j.claimed[hash] || key == "" || p.Tenant != tenant || p.Subject != subject || !p.ExpiresAt.After(time.Now()) {
		return Plan{}, errors.New("claim denied")
	}
	j.claimed[hash] = true
	j.states = append(j.states, "outcome_unknown")
	return p, nil
}
func (j *fixtureJournal) Finish(ctx context.Context, hash, state string, out map[string]any) error {
	j.mu.Lock()
	defer j.mu.Unlock()
	j.states = append(j.states, state)
	return nil
}
func TestNativeMailPlanApplyAndNeverReplayUnknown(t *testing.T) {
	for _, unknown := range []bool{false, true} {
		t.Run(map[bool]string{false: "submitted", true: "unknown"}[unknown], func(t *testing.T) {
			sends, drafts := 0, 0
			c, srv := collaborationFixture(t, func(w http.ResponseWriter, r *http.Request) {
				if r.URL.Path == "/jmap/session" {
					writeJSON(w, 200, map[string]any{"apiUrl": "/jmap/", "capabilities": map[string]any{collaborationMail: map[string]any{}, submissionCapability: map[string]any{}}, "accounts": map[string]any{"acct": map[string]any{"accountCapabilities": map[string]any{collaborationMail: map[string]any{}, submissionCapability: map[string]any{}}}}})
					return
				}
				method, args := collaborationDecodeCall(t, r)
				result := map[string]any{"accountId": "acct"}
				switch method {
				case "Identity/get":
					result["list"] = []any{map[string]any{"id": "sender", "email": "alice@example.test"}}
				case "Mailbox/get":
					result["list"] = []any{map[string]any{"id": "drafts", "role": "drafts", "myRights": map[string]any{"mayAddItems": true}}}
				case "Email/set":
					drafts++
					result["created"] = map[string]any{"message": map[string]any{"id": "email-one"}}
				case "EmailSubmission/set":
					sends++
					if unknown {
						w.WriteHeader(503)
						return
					}
					result["created"] = map[string]any{"submission": map[string]any{"id": "submission-one"}}
					if args["create"] == nil {
						t.Fatal("no create")
					}
				default:
					t.Fatalf("unexpected native method %s", method)
				}
				writeJSON(w, 200, map[string]any{"methodResponses": []any{[]any{method, result, "0"}}})
			})
			defer srv.Close()
			c.access.Scopes = append(c.access.Scopes, "mail.send")
			j := newJournal()
			plan, err := c.MailPlan(context.Background(), j, "connection://own", Mail{From: "alice@example.test", To: []Address{{Email: "bob@example.test"}}, Subject: "fixture", Text: "isolated provider"})
			if err != nil {
				t.Fatal(err)
			}
			if drafts != 0 || sends != 0 {
				t.Fatal("plan mutated provider")
			}
			result, err := c.MailApply(context.Background(), j, "connection://own", plan.Hash, "one")
			if unknown && err == nil {
				t.Fatal("unknown claimed success")
			}
			if !unknown && (err != nil || result["deliveryVerified"] != false) {
				t.Fatalf("bad result %v %v", result, err)
			}
			if _, err = c.MailApply(context.Background(), j, "connection://own", plan.Hash, "one"); err == nil {
				t.Fatal("replayed claim")
			}
			if drafts != 1 || sends != 1 {
				t.Fatalf("write replay: draft %d send %d", drafts, sends)
			}
		})
	}
}
func TestAdminPatchIsBounded(t *testing.T) {
	for _, patch := range []map[string]any{{"password": "bad"}, {"roles": []string{"admin"}}, {"quotas/arbitrary": float64(1)}, {"description": true}, {"quotas/maxDiskQuota": float64(0)}} {
		if validateAdminPatch("Account", patch) == nil {
			t.Fatalf("allowed %v", patch)
		}
	}
	if validateAdminPatch("Account", map[string]any{"description": "bounded", "quotas/maxEmails": float64(20)}) != nil {
		t.Fatal("valid patch rejected")
	}
}

func TestManagementProvisionAndUpdateUseExplicitSnapshotsAndReadback(t *testing.T) {
	creates, updates := 0, 0
	description := "old"
	c, srv := collaborationFixture(t, func(w http.ResponseWriter, r *http.Request) {
		if r.URL.Path == "/jmap/session" {
			writeJSON(w, 200, map[string]any{"apiUrl": "/jmap/", "capabilities": map[string]any{managementCapability: map[string]any{}}})
			return
		}
		var body struct {
			Calls [][]json.RawMessage `json:"methodCalls"`
		}
		if json.NewDecoder(r.Body).Decode(&body) != nil || len(body.Calls) != 1 {
			t.Fatal("bad native body")
		}
		var method string
		var args map[string]any
		_ = json.Unmarshal(body.Calls[0][0], &method)
		_ = json.Unmarshal(body.Calls[0][1], &args)
		result := map[string]any{}
		switch method {
		case "x:Domain/get":
			result["list"] = []any{map[string]any{"id": "domain", "name": "example.test"}}
		case "x:Account/query":
			result["ids"] = []any{}
		case "x:Account/get":
			ids := args["ids"].([]any)
			if len(ids) == 0 {
				result["list"] = []any{}
			} else {
				result["list"] = []any{map[string]any{"id": "user", "name": "alice", "domainId": "domain", "description": description}}
			}
		case "x:Account/set":
			if _, exists := args["ifInState"]; exists {
				t.Fatal("registry API does not expose client CAS")
			}
			if create := collaborationMap(args["create"]); len(create) > 0 {
				creates++
				fields := collaborationMap(create["user"])
				if fields["@type"] != "User" || fields["credentials"] != nil || fields["roles"] != nil {
					t.Fatal("unbounded provisioning")
				}
				result["created"] = map[string]any{"user": map[string]any{"id": "user"}}
			} else {
				updates++
				description = collaborationString(collaborationMap(collaborationMap(args["update"])["user"]), "description")
				result["updated"] = map[string]any{"user": nil}
			}
		default:
			t.Fatalf("unexpected admin call %s", method)
		}
		writeJSON(w, 200, map[string]any{"methodResponses": []any{[]any{method, result, "admin"}}})
	})
	defer srv.Close()
	c.access.Scopes = append(c.access.Scopes, "admin.manage")
	a := Admin{Data: c, ManagementScope: true, AllowedDomains: []string{"domain"}}
	j := newJournal()
	plan, err := a.ProvisionPlan(context.Background(), j, "connection://admin", "domain", "alice", "new")
	if err != nil {
		t.Fatal(err)
	}
	if creates != 0 {
		t.Fatal("planning created account")
	}
	out, err := a.ProvisionApply(context.Background(), j, "connection://admin", plan.Hash, "create")
	if err != nil || out["credentialsProvisioned"] != false {
		t.Fatalf("bad provision %v %v", out, err)
	}
	if _, err = a.ProvisionApply(context.Background(), j, "connection://admin", plan.Hash, "create"); err == nil {
		t.Fatal("provision replay")
	}
	plan, err = a.Plan(context.Background(), j, "connection://admin", "Account", "user", map[string]any{"description": "new"})
	if err != nil {
		t.Fatal(err)
	}
	description = "external writer"
	if _, err = a.Apply(context.Background(), j, "connection://admin", plan.Hash, "stale"); err == nil {
		t.Fatal("stale approved snapshot was accepted")
	}
	if updates != 0 {
		t.Fatal("stale snapshot performed native update")
	}
	if _, err = a.Apply(context.Background(), j, "connection://admin", plan.Hash, "stale"); err == nil {
		t.Fatal("stale claim was replayable")
	}
	plan, err = a.Plan(context.Background(), j, "connection://admin", "Account", "user", map[string]any{"description": "new"})
	if err != nil {
		t.Fatal(err)
	}
	if _, err = a.Apply(context.Background(), j, "connection://admin", plan.Hash, "update"); err != nil {
		t.Fatal(err)
	}
	if creates != 1 || updates != 1 {
		t.Fatal("management replay")
	}
}

func TestManagementDomainBoundaryDeniesBeforeMutation(t *testing.T) {
	calls := 0
	c, srv := collaborationFixture(t, func(w http.ResponseWriter, r *http.Request) { calls++; t.Fatal("unauthorized native call") })
	defer srv.Close()
	for _, a := range []Admin{{Data: c, ManagementScope: true}, {Data: c, ManagementScope: true, AllowedDomains: []string{"other"}}} {
		if _, err := a.Read(context.Background(), "Domain", "domain"); err == nil {
			t.Fatal("unbound domain allowed")
		}
		if _, err := a.ProvisionPlan(context.Background(), newJournal(), "connection://admin", "domain", "alice", "bounded"); err == nil {
			t.Fatal("unbound account provisioning allowed")
		}
	}
	if calls != 0 {
		t.Fatal("unauthorized upstream request")
	}
}

func TestManagementOnlyBindingDoesNotGrantContentRead(t *testing.T) {
	client, srv := collaborationFixture(t, func(w http.ResponseWriter, r *http.Request) {
		if r.URL.Path == "/jmap/session" {
			writeJSON(w, 200, map[string]any{"apiUrl": "/jmap/", "capabilities": map[string]any{managementCapability: map[string]any{}}})
			return
		}
		var input struct {
			Calls [][]json.RawMessage `json:"methodCalls"`
		}
		if json.NewDecoder(r.Body).Decode(&input) != nil {
			t.Fatal("bad admin input")
		}
		var method, tag string
		_ = json.Unmarshal(input.Calls[0][0], &method)
		_ = json.Unmarshal(input.Calls[0][2], &tag)
		if method != "x:Account/get" {
			t.Fatalf("content read from management scope: %s", method)
		}
		writeJSON(w, 200, map[string]any{"methodResponses": []any{[]any{method, map[string]any{"state": "state", "list": []any{map[string]any{"id": "account", "domainId": "domain"}}}, tag}}})
	})
	defer srv.Close()
	access := client.access
	access.Scopes = []string{"admin.manage"}
	bound, err := New(Principal{Tenant: access.Tenant, Subject: access.Subject}, access, srv.URL)
	if err != nil {
		t.Fatal("management binding rejected", err)
	}
	if _, err = bound.MailQuery(context.Background(), "", "", 0, 10); err == nil {
		t.Fatal("admin.manage granted mailbox read")
	}
	if _, err = (Admin{Data: bound, ManagementScope: true, AllowedDomains: []string{"domain"}}).Read(context.Background(), "Account", "account"); err != nil {
		t.Fatal("management route unavailable", err)
	}
	if _, err = (Admin{Data: bound, ManagementScope: false, AllowedDomains: []string{"domain"}}).Read(context.Background(), "Account", "account"); err == nil {
		t.Fatal("admin scope bypassed management role")
	}
}
