package stalwart

import (
	"context"
	"encoding/json"
	"errors"
	"net/http"
	"strings"
	"testing"
	"time"
)

type fixtureCustody struct {
	records    map[string]CredentialRecord
	secret     string
	probeFails bool
	actions    []string
}

func (c *fixtureCustody) Describe(ctx context.Context, ref string) (CredentialRecord, error) {
	r, ok := c.records[ref]
	if !ok {
		return r, errors.New("not found")
	}
	return r, nil
}
func (c *fixtureCustody) Deposit(ctx context.Context, r CredentialRecord, secret string, expiry time.Time) (string, error) {
	if !strings.HasPrefix(secret, "app_") {
		return "", errors.New("bad secret")
	}
	r.Reference = "credential://new"
	c.records[r.Reference] = r
	c.secret = secret
	c.actions = append(c.actions, "deposit")
	return r.Reference, nil
}
func (c *fixtureCustody) Probe(ctx context.Context, ref string) error {
	c.actions = append(c.actions, "probe")
	if c.probeFails {
		return errors.New("fixture auth rejected")
	}
	return nil
}
func (c *fixtureCustody) Activate(ctx context.Context, ref string) error {
	c.actions = append(c.actions, "activate")
	return nil
}
func (c *fixtureCustody) Revoke(ctx context.Context, ref string) error {
	c.actions = append(c.actions, "revoke")
	r := c.records[ref]
	r.Revoked = true
	c.records[ref] = r
	return nil
}
func TestNativeAppPasswordRotationCustodyAndRetainedOldOnFailedProbe(t *testing.T) {
	for _, failedProbe := range []bool{false, true} {
		t.Run(map[bool]string{false: "verified", true: "failed_probe"}[failedProbe], func(t *testing.T) {
			oldExists := true
			creates, destroys := 0, 0
			client, srv := collaborationFixture(t, func(w http.ResponseWriter, r *http.Request) {
				if r.URL.Path == "/jmap/session" {
					writeJSON(w, 200, map[string]any{"apiUrl": "/jmap/", "capabilities": map[string]any{managementCapability: map[string]any{}}, "accounts": map[string]any{"acct": map[string]any{"accountCapabilities": map[string]any{managementCapability: map[string]any{}}}}})
					return
				}
				var input struct {
					Account string              `json:"accountId"`
					Calls   [][]json.RawMessage `json:"methodCalls"`
				}
				if json.NewDecoder(r.Body).Decode(&input) != nil || input.Account != "acct" {
					t.Fatal("unbound target account")
				}
				var method, tag string
				var args map[string]any
				_ = json.Unmarshal(input.Calls[0][0], &method)
				_ = json.Unmarshal(input.Calls[0][1], &args)
				_ = json.Unmarshal(input.Calls[0][2], &tag)
				result := map[string]any{"state": "credential-state"}
				switch method {
				case "x:AppPassword/get":
					result["list"] = []any{}
					if oldExists {
						result["list"] = []any{map[string]any{"id": "old"}}
					}
					for _, v := range args["properties"].([]any) {
						if v == "secret" {
							t.Fatal("secret metadata requested")
						}
					}
				case "x:AppPassword/set":
					if created := collaborationMap(args["create"]); len(created) > 0 {
						creates++
						fields := collaborationMap(created["replacement"])
						permissions := collaborationMap(fields["permissions"])
						if permissions["@type"] != "Replace" || len(collaborationMap(permissions["permissions"])) != 2 {
							t.Fatal("unbounded credential permissions")
						}
						result["created"] = map[string]any{"replacement": map[string]any{"id": "new", "secret": "app_one-time-private"}}
					} else {
						destroys++
						if failedProbe {
							t.Fatal("old revoked before failed replacement probe")
						}
						if args["ifInState"] != "credential-state" {
							t.Fatal("missing revoke state")
						}
						oldExists = false
						result["destroyed"] = []any{"old"}
					}
				default:
					t.Fatal("unexpected credential method")
				}
				writeJSON(w, 200, map[string]any{"methodResponses": []any{[]any{method, result, tag}}})
			})
			defer srv.Close()
			custody := &fixtureCustody{records: map[string]CredentialRecord{"credential://old": {Reference: "credential://old", Tenant: "team", Subject: "alice", AccountID: "acct", ProviderID: "old"}}, probeFails: failedProbe}
			manager := CredentialManager{Client: client, Custody: custody, Authorized: true}
			journal := newJournal()
			plan, err := manager.Plan(context.Background(), journal, "connection://own", "credential://old", "rotate", time.Now().Add(time.Hour))
			if err != nil {
				t.Fatal(err)
			}
			raw, _ := json.Marshal(plan)
			if strings.Contains(string(raw), "app_one") {
				t.Fatal("secret in plan")
			}
			result, err := manager.Apply(context.Background(), journal, "connection://own", plan.Hash, "rotate-once")
			if failedProbe {
				if err == nil || !oldExists || destroys != 0 {
					t.Fatal("failed probe changed old credential")
				}
			} else {
				if err != nil || oldExists || destroys != 1 || result["secretMaterialReturned"] != false {
					t.Fatalf("invalid rotation %v %v", result, err)
				}
			}
			raw, _ = json.Marshal(result)
			if strings.Contains(string(raw), "app_one") {
				t.Fatal("secret returned")
			}
			if _, err = manager.Apply(context.Background(), journal, "connection://own", plan.Hash, "rotate-once"); err == nil {
				t.Fatal("replayed credential rotation")
			}
			if creates != 1 {
				t.Fatal("duplicate native credential")
			}
		})
	}
}
