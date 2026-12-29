//go:build providerqa

package eighti

import (
	"context"
	"encoding/json"
	"fmt"
	stalwart "github.com/8iops/agent-gitops/runtime/stalwart-adapter"
	"net/http"
	"net/http/httptest"
	"os"
	"path/filepath"
	"strings"
	"sync/atomic"
	"testing"
	"time"
)

func TestPostgreSQLStalwartNativeMailAndFreshBinding(t *testing.T) {
	for _, lost := range []bool{false, true} {
		t.Run(fmt.Sprint("lost-", lost), func(t *testing.T) { testNativeMail(t, lost) })
	}
}
func testNativeMail(t *testing.T, lost bool) {
	dsn := os.Getenv("EIGHTI_TEST_DATABASE_URL")
	if dsn == "" {
		t.Skip("explicit disposable PostgreSQL required")
	}
	r, e := Open(context.Background(), dsn)
	if e != nil {
		t.Fatal(e)
	}
	defer r.Close()
	var drafts, sends, subscriptions, cards atomic.Int64
	provider := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, req *http.Request) {
		if req.Header.Get("Authorization") != "Bearer provider-only-fixture" {
			http.Error(w, "unauthorized", 401)
			return
		}
		if req.URL.Path == "/jmap/session" {
			JSON(w, map[string]any{"apiUrl": "/jmap/", "capabilities": map[string]any{"urn:stalwart:jmap": map[string]any{}, "urn:ietf:params:jmap:contacts": map[string]any{}, "urn:ietf:params:jmap:calendars": map[string]any{}, "urn:ietf:params:jmap:mail": map[string]any{}, "urn:ietf:params:jmap:submission": map[string]any{}}, "accounts": map[string]any{"acct": map[string]any{"accountCapabilities": map[string]any{"urn:ietf:params:jmap:contacts": map[string]any{}, "urn:ietf:params:jmap:calendars": map[string]any{}, "urn:ietf:params:jmap:mail": map[string]any{}, "urn:ietf:params:jmap:submission": map[string]any{}}}}})
			return
		}
		var call struct {
			Calls [][]json.RawMessage `json:"methodCalls"`
		}
		if json.NewDecoder(req.Body).Decode(&call) != nil || len(call.Calls) != 1 {
			t.Error("bad native JMAP")
			http.Error(w, "invalid", 400)
			return
		}
		var method string
		json.Unmarshal(call.Calls[0][0], &method)
		out := map[string]any{"accountId": "acct"}
		switch method {
		case "x:Account/query":
			JSON(w, map[string]any{"methodResponses": []any{[]any{method, map[string]any{"ids": []string{"acct"}}, "admin"}}})
			return
		case "x:Account/get":
			JSON(w, map[string]any{"methodResponses": []any{[]any{method, map[string]any{"list": []any{map[string]any{"id": "acct", "name": "fixture", "domainId": "test", "credentials": "secret-fixture"}}}, "admin"}}})
			return
		case "Calendar/get":
			out["state"] = "calendar-state"
			out["list"] = []any{map[string]any{"id": "calendar", "isSubscribed": subscriptions.Load() > 0, "myRights": map[string]bool{"mayReadItems": true}}}
		case "Calendar/set":
			subscriptions.Add(1)
			out["updated"] = map[string]any{"calendar": nil}
		case "AddressBook/get":
			out["state"] = "book-state"
			out["list"] = []any{map[string]any{"id": "book", "myRights": map[string]bool{"mayWrite": true}}}
		case "ContactCard/get":
			out["state"] = "card-state"
			out["list"] = []any{}
			if cards.Load() > 0 {
				out["list"] = []any{map[string]any{"id": "card", "addressBookIds": map[string]bool{"book": true}, "name": map[string]string{"full": "Example"}, "emails": map[string]any{"work": map[string]string{"address": "biz@example.test"}}}}
			}
		case "ContactCard/set":
			cards.Add(1)
			out["created"] = map[string]any{"card": map[string]string{"id": "card"}}
		case "Identity/get":
			out["list"] = []any{map[string]any{"id": "sender", "email": "alice@example.test"}}
		case "Mailbox/get":
			out["list"] = []any{map[string]any{"id": "drafts", "role": "drafts", "myRights": map[string]any{"mayAddItems": true}}}
		case "Email/set":
			drafts.Add(1)
			out["created"] = map[string]any{"message": map[string]any{"id": "email-one"}}
		case "EmailSubmission/set":
			sends.Add(1)
			if lost {
				connection, _, err := w.(http.Hijacker).Hijack()
				if err != nil {
					t.Error(err)
				}
				connection.Close()
				return
			}
			out["created"] = map[string]any{"submission": map[string]any{"id": "submission-one"}}
		default:
			t.Errorf("unexpected method %s", method)
		}
		JSON(w, map[string]any{"methodResponses": []any{[]any{method, out, "0"}}})
	}))
	defer provider.Close()
	credentialRef := "credential://stalwart/customer/" + strings.Repeat("c", 32)
	file := filepath.Join(t.TempDir(), "credential.json")
	projection := CredentialProjection{CredentialRef: credentialRef, Tenant: "customer", Subject: "owner", Origin: provider.URL, AccountID: "acct", ExpiresAt: time.Now().Add(10 * time.Minute), CredentialType: "oauth-access-token", AccessToken: "provider-only-fixture", Scopes: []string{"mail.read", "mail.send", "contacts.read", "contacts.write", "calendar.read", "calendar.subscribe"}}
	raw, _ := json.Marshal(projection)
	os.WriteFile(file, raw, 0600)
	r.stalwart = &StalwartConfig{Origin: provider.URL, CredentialFiles: map[string]string{credentialRef: file}}
	connection, e := r.registerConnection(context.Background(), Principal{"owner", "customer", "operator"}, credentialRef, []string{"mail.read", "mail.send", "contacts.read", "contacts.write", "calendar.read", "calendar.subscribe"})
	if e != nil {
		t.Fatal(e)
	}

	projection.Subject = "manager"
	projection.CredentialRef = "credential://stalwart/customer/" + strings.Repeat("d", 32)
	projection.Scopes = []string{"admin.manage"}
	projection.ManagementDomains = []string{"test"}
	raw, _ = json.Marshal(projection)
	managerFile := filepath.Join(t.TempDir(), "admin.json")
	if err := os.WriteFile(managerFile, raw, 0600); err != nil {
		t.Fatal(err)
	}
	r.stalwart.CredentialFiles[projection.CredentialRef] = managerFile
	manager, err := r.registerConnection(context.Background(), Principal{"manager", "customer", "admin"}, projection.CredentialRef, projection.Scopes)
	if err != nil {
		t.Fatal(err)
	}
	server := httptest.NewServer(r.Handler(authFunc(func(_ context.Context, s string) (Principal, error) {
		if s == "manager" {
			return Principal{s, "customer", "admin"}, nil
		}
		return Principal{s, "customer", "operator"}, nil
	})))
	t.Cleanup(server.Close)
	admin := mailClient(t, server.URL, "manager")
	query := map[string]any{"connectionRef": manager.Ref, "domainId": "test", "position": 0, "limit": 5}
	page := callMailTool(t, admin, "admin_accounts_query", query, 200)
	if page["count"] != float64(1) || strings.Contains(fmt.Sprint(page), "secret-fixture") {
		t.Fatal("account projection")
	}
	query["domainId"] = "outside"
	callMailTool(t, admin, "admin_accounts_query", query, 403)
	owner := mailClient(t, server.URL, "owner")
	args := map[string]any{"connectionRef": connection.Ref}
	checkMailDiscovery(t, owner, connection.Ref, true)
	callMailTool(t, owner, "mail_mailboxes", args, 200)
	callMailTool(t, mailClient(t, server.URL, "other"), "mail_mailboxes", args, 403)
	call := func(path, body string) *http.Response {
		request, _ := http.NewRequest("POST", server.URL+path, strings.NewReader(body))
		request.Header.Set("Authorization", "Bearer owner")
		res, e := server.Client().Do(request)
		if e != nil {
			t.Fatal(e)
		}
		return res
	}
	planResponse := call("/v1/mail/send/plan", `{"connectionRef":"`+connection.Ref+`","mail":{"from":"alice@example.test","to":[{"email":"bob@example.test"}],"subject":"bounded","text":"private business text"}}`)
	var plan stalwart.Plan
	json.NewDecoder(planResponse.Body).Decode(&plan)
	planResponse.Body.Close()
	if planResponse.StatusCode != 200 || len(plan.Hash) != 64 {
		t.Fatalf("plan %d %+v", planResponse.StatusCode, plan)
	}
	if drafts.Load() != 0 || sends.Load() != 0 {
		t.Fatal("plan wrote provider")
	}
	if !lost {
		for op, fields := range map[string]map[string]any{
			"contacts_write":     {"collection": "book", "name": "Example", "email": "biz@example.test"},
			"calendar_subscribe": {"id": "calendar"},
		} {
			fields["connectionRef"] = connection.Ref
			plan := callMailTool(t, owner, op+"_plan", fields, 200)
			submit := map[string]any{"planHash": plan["planHash"], "connectionRef": connection.Ref, "idempotencyKey": "fixture-" + op}
			result := callMailTool(t, owner, op+"_apply", submit, 200)
			if result["verified"] != true {
				t.Fatal("unverified MCP result")
			}
			callMailTool(t, owner, op+"_apply", submit, 409)
		}
		if cards.Load() != 1 || subscriptions.Load() != 1 {
			t.Fatal("unexpected number of JMAP writes")
		}
		mail := map[string]any{"from": "alice@example.test", "to": []map[string]string{{"email": "bob@example.test"}}, "subject": "MCP", "text": "canary"}
		preview := callMailTool(t, owner, "mail_send_plan", map[string]any{"connectionRef": connection.Ref, "mail": mail}, 200)
		apply := map[string]any{"connectionRef": connection.Ref, "planHash": preview["planHash"], "idempotencyKey": "mcp-mail-canary-01"}
		callMailTool(t, owner, "mail_send_apply", apply, 200)
		callMailTool(t, owner, "mail_send_apply", apply, 409)
		if drafts.Swap(0) != 1 || sends.Swap(0) != 1 {
			t.Fatal("MCP send was replayed")
		}
	}
	body := `{"connectionRef":"` + connection.Ref + `","planHash":"` + plan.Hash + `","idempotencyKey":"independent-mail-` + fmt.Sprint(lost) + `-0001"}`
	response := call("/v1/mail/send/apply", body)
	response.Body.Close()
	expected := 200
	if lost {
		expected = 409
	}
	if response.StatusCode != expected || drafts.Load() != 1 || sends.Load() != 1 {
		t.Fatalf("apply %d/%d/%d", response.StatusCode, drafts.Load(), sends.Load())
	}
	operation := response.Header.Get("X-Operation-ID")
	var state string
	if e = r.s.db.QueryRow("SELECT state FROM eighti.operations WHERE operation_id=?", operation).Scan(&state); e != nil || (lost && state != "Unknown") || (!lost && state != "Completed") {
		t.Fatalf("state %s %v", state, e)
	}
	var receipt string
	if e = r.s.db.QueryRow("SELECT response::text FROM eighti.operations WHERE operation_id=?", operation).Scan(&receipt); e != nil || strings.Contains(receipt, "private business") || strings.Contains(receipt, "provider-only") {
		t.Fatal("private provider body retained")
	}
	response = call("/v1/mail/send/apply", body)
	response.Body.Close()
	if response.StatusCode == 200 || drafts.Load() != 1 || sends.Load() != 1 {
		t.Fatal("mutation replay")
	}
	_, e = r.s.db.Exec("UPDATE eighti.collaboration_connections SET state='Revoked' WHERE ref=?", connection.Ref)
	if e != nil {
		t.Fatal(e)
	}
	response = call("/v1/mail/mailboxes", `{"connectionRef":"`+connection.Ref+`"}`)
	response.Body.Close()
	checkMailDiscovery(t, owner, connection.Ref, false)
	callMailTool(t, owner, "mail_mailboxes", args, 403)
	if response.StatusCode != 403 {
		t.Fatalf("fresh revoked binding %d", response.StatusCode)
	}
}

func TestAllComponentBoundaryErrors(t *testing.T) {
	for _, authenticated := range []bool{false, true} {
		r := &Runtime{}
		h := r.Handler(authFunc(func(context.Context, string) (Principal, error) {
			return Principal{"owner", "customer", "operator"}, nil
		}))
		for _, path := range stalwartPaths {
			request := httptest.NewRequest("POST", path, strings.NewReader("{}"))
			if authenticated {
				request.Header.Set("Authorization", "Bearer owner")
			}
			w := httptest.NewRecorder()
			h.ServeHTTP(w, request)
			want := 401
			if authenticated {
				want = 503
			}
			var out Response
			if json.Unmarshal(w.Body.Bytes(), &out) != nil || w.Code != want || out.Error == nil || out.OperationID == "" {
				t.Fatalf("boundary %s %d %s", path, w.Code, w.Body.String())
			}
		}
	}
}

func TestPostgreSQLAllComponentResolverDenials(t *testing.T) {
	dsn := os.Getenv("EIGHTI_TEST_DATABASE_URL")
	if dsn == "" {
		t.Skip("explicit disposable PostgreSQL required")
	}
	r, e := Open(context.Background(), dsn)
	if e != nil {
		t.Fatal(e)
	}
	defer r.Close()
	r.stalwart = &StalwartConfig{Origin: "https://provider.customer", CredentialFiles: map[string]string{}}
	var doc struct {
		Paths map[string]map[string]struct {
			RequestBody struct {
				Content map[string]struct{ Schema map[string]any }
			}
		}
	}
	if e = json.Unmarshal(stalwart.OpenAPI, &doc); e != nil {
		t.Fatal(e)
	}
	var sample func(map[string]any) any
	sample = func(schema map[string]any) any {
		if values, ok := schema["enum"].([]any); ok {
			return values[0]
		}
		switch schema["type"] {
		case "object":
			out := map[string]any{}
			props, _ := schema["properties"].(map[string]any)
			required, _ := schema["required"].([]any)
			for _, k := range required {
				out[k.(string)] = sample(props[k.(string)].(map[string]any))
				switch k.(string) {
				case "planHash":
					out[k.(string)] = strings.Repeat("a", 64)
				case "idempotencyKey":
					out[k.(string)] = "bounded-key-0001"
				case "patch":
					out[k.(string)] = map[string]any{"description": "bounded"}
				case "from", "email":
					out[k.(string)] = "alice@example.test"
				case "timezone":
					out[k.(string)] = "UTC"
				case "href":
					out[k.(string)] = "/dav/a"
				case "name":
					out[k.(string)] = "alice"
				}
			}
			return out
		case "array":
			return []any{sample(schema["items"].(map[string]any))}
		case "integer", "number":
			if n, ok := schema["minimum"]; ok {
				return n
			}
			return 1
		case "boolean":
			return true
		}
		if schema["format"] == "date-time" {
			return "2026-12-07T10:00:00Z"
		}
		n := 1
		if x, ok := schema["minLength"].(float64); ok {
			n = int(x)
		}
		return strings.Repeat("a", n)
	}
	h := r.Handler(authFunc(func(context.Context, string) (Principal, error) {
		return Principal{"owner", "customer", "operator"}, nil
	}))
	for _, path := range stalwartPaths {
		schema := doc.Paths[path]["post"].RequestBody.Content["application/json"].Schema
		body, _ := json.Marshal(sample(schema))
		request := httptest.NewRequest("POST", path, strings.NewReader(string(body)))
		request.Header.Set("Authorization", "Bearer owner")
		w := httptest.NewRecorder()
		h.ServeHTTP(w, request)
		var out Response
		if json.Unmarshal(w.Body.Bytes(), &out) != nil || w.Code != 403 || out.Error == nil || out.OperationID == "" {
			t.Fatalf("resolver boundary %s %s %d %s", path, body, w.Code, w.Body.String())
		}
	}
}
