package stalwart

import (
	"context"
	"encoding/json"
	"net/http"
	"strings"
	"testing"
)

func TestAccountPageRejectsWrongDomainAndRedacts(t *testing.T) {
	c, srv := collaborationFixture(t, func(w http.ResponseWriter, r *http.Request) {
		if r.URL.Path == "/jmap/session" {
			writeJSON(w, 200, map[string]any{"apiUrl": "/jmap/", "capabilities": map[string]any{managementCapability: map[string]any{}}})
			return
		}
		var body struct {
			Calls [][]json.RawMessage `json:"methodCalls"`
		}
		if json.NewDecoder(r.Body).Decode(&body) != nil || len(body.Calls) != 1 {
			t.Error("request")
			return
		}
		var method string
		var args map[string]any
		_ = json.Unmarshal(body.Calls[0][0], &method)
		_ = json.Unmarshal(body.Calls[0][1], &args)
		result := map[string]any{}
		switch method {
		case "x:Account/query":
			if args["limit"] != float64(2) {
				t.Error("limit")
			}
			result["ids"] = []string{"user"}
		case "x:Account/get":
			result["list"] = []any{map[string]any{"id": "user", "name": "alice", "domainId": "a", "credentials": "private", "description": map[string]any{"secret": "private"}}}
		default:
			t.Error("unexpected method")
		}
		writeJSON(w, 200, map[string]any{"methodResponses": []any{[]any{method, result, "admin"}}})
	})
	defer srv.Close()
	c.access.Scopes = append(c.access.Scopes, "admin.manage")
	admin := Admin{Data: c, ManagementScope: true, AllowedDomains: []string{"a", "b"}}
	page, err := admin.Accounts(context.Background(), "a", 0, 2)
	raw, _ := json.Marshal(page)
	if err != nil || !strings.Contains(string(raw), "alice") || strings.Contains(string(raw), "private") {
		t.Fatal("invalid projection", err)
	}
	for _, domain := range []string{"b", "unauthorized"} {
		if _, err := admin.Accounts(context.Background(), domain, 0, 2); err == nil {
			t.Fatal("domain mismatch")
		}
	}
	admin.ManagementScope = false
	if _, err := admin.Accounts(context.Background(), "a", 0, 2); err == nil {
		t.Fatal("missing management scope")
	}
}

func TestOrdinaryAccountPolicy(t *testing.T) {
	row := map[string]any{"@type": "User", "roles": map[string]any{"@type": "User"}, "domainId": "a", "aliases": map[string]any{}, "permissions": map[string]any{"@type": "Merge", "enabledPermissions": map[string]any{}, "disabledPermissions": map[string]any{"imapAuthenticate": true}}}
	a := Admin{}
	alias := map[string]any{"domainId": "a", "enabled": true, "name": "courier"}
	patch := map[string]any{"loginBlocked": true, "aliases": map[string]any{"0": alias}}
	if err := validateAdminPatch("Account", patch); err != nil {
		t.Fatal(err)
	}
	native, err := a.accountPatch(context.Background(), row, patch)
	if err != nil {
		t.Fatal(err)
	}
	flags := collaborationMap(collaborationMap(native["permissions"])["disabledPermissions"])
	if native["loginBlocked"] != nil || flags["authenticate"] != true || flags["imapAuthenticate"] != true {
		t.Fatal("deny not preserved")
	}
	resumed, err := loginPatch(native["permissions"], false)
	if err != nil || collaborationMap(resumed["disabledPermissions"])["authenticate"] != nil || collaborationMap(resumed["disabledPermissions"])["imapAuthenticate"] != true {
		t.Fatal("resume changed unrelated policy")
	}
	alias["domainId"] = "b"
	if _, err = a.accountPatch(context.Background(), row, patch); err == nil {
		t.Fatal("foreign alias")
	}
	if _, err = loginPatch(map[string]any{"@type": "Replace"}, true); err == nil {
		t.Fatal("custom permissions overwritten")
	}
	if _, ok := safePermissions(map[string]any{"@type": "Merge", "opaque": "private"}); ok {
		t.Fatal("incomplete projection")
	}
}
