package stalwart

import (
	"context"
	"encoding/json"
	"errors"
	"fmt"
	"net/http"
	"net/http/httptest"
	"os"
	"strings"
	"sync"
	"testing"
	"time"
)

// Test-only provider protocol fixture. No production custody or live mail is used.
func TestContractFixtureProcess(t *testing.T) {
	ready := os.Getenv("STALWART_FIXTURE_READY")
	if ready == "" {
		t.Skip("contract harness starts this fixture explicitly")
	}
	var mu sync.Mutex
	description := "fixture"
	subscribed := false
	participation := "needs-action"
	accountExists := false
	accountName := "alice"
	provider := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		mu.Lock()
		defer mu.Unlock()
		if r.Header.Get("Authorization") != "Bearer native-fixture-secret" {
			w.WriteHeader(403)
			return
		}
		if strings.HasPrefix(r.URL.Path, "/dav/file/alice/") {
			if r.Method == "PROPFIND" {
				w.Header().Set("Content-Type", "application/xml")
				w.WriteHeader(207)
				_, _ = w.Write([]byte(`<d:multistatus xmlns:d="DAV:"><d:response><d:href>/dav/file/alice/readme.txt</d:href><d:propstat><d:prop><d:displayname>readme.txt</d:displayname><d:getcontenttype>text/plain</d:getcontenttype><d:getcontentlength>7</d:getcontentlength><d:getetag>fixture</d:getetag></d:prop><d:status>HTTP/1.1 200 OK</d:status></d:propstat></d:response></d:multistatus>`))
				return
			}
			w.Header().Set("Content-Type", "text/plain")
			_, _ = w.Write([]byte("fixture"))
			return
		}
		if r.URL.Path == "/jmap/session" {
			caps := map[string]any{}
			for _, key := range []string{collaborationMail, collaborationCalendars, collaborationContacts, collaborationFiles, submissionCapability, managementCapability} {
				caps[key] = map[string]any{}
			}
			writeJSON(w, 200, map[string]any{"apiUrl": "/jmap/", "capabilities": caps, "accounts": map[string]any{"acct": map[string]any{"accountCapabilities": caps}}})
			return
		}
		var body struct {
			Calls [][]json.RawMessage `json:"methodCalls"`
		}
		if json.NewDecoder(r.Body).Decode(&body) != nil || len(body.Calls) != 1 {
			writeJSON(w, 400, map[string]string{"error": "bad fixture call"})
			return
		}
		var method, tag string
		var args map[string]any
		_ = json.Unmarshal(body.Calls[0][0], &method)
		_ = json.Unmarshal(body.Calls[0][1], &args)
		_ = json.Unmarshal(body.Calls[0][2], &tag)
		result := map[string]any{"accountId": "acct", "state": "fixture-state"}
		id := "item"
		if ids, ok := args["ids"].([]any); ok && len(ids) > 0 {
			id, _ = ids[0].(string)
		}
		switch method {
		case "Identity/get":
			result["list"] = []any{map[string]any{"id": "identity", "email": "alice@example.test"}}
		case "ParticipantIdentity/get":
			result["list"] = []any{map[string]any{"id": "identity", "calendarAddress": "mailto:alice@example.test"}}
		case "Mailbox/get":
			result["list"] = []any{map[string]any{"id": "drafts", "name": "Drafts", "role": "drafts", "myRights": map[string]any{"mayAddItems": true}}}
		case "Email/query", "ContactCard/query", "CalendarEvent/query":
			result["ids"] = []any{}
		case "Email/get":
			result["list"] = []any{map[string]any{"id": id, "subject": "Fixture", "textBody": []any{}, "bodyValues": map[string]any{}}}
		case "AddressBook/get":
			result["list"] = []any{map[string]any{"id": "contacts", "name": "Contacts", "myRights": map[string]any{"mayWrite": true}}}
		case "ContactCard/get":
			result["list"] = []any{map[string]any{"id": id, "name": map[string]any{"full": "Fixture"}, "addressBookIds": map[string]any{"contacts": true}, "emails": map[string]any{"work": map[string]any{"address": "biz@example.test"}}}}
			if ids, ok := args["ids"].([]any); ok && len(ids) == 0 {
				result["list"] = []any{}
			}
		case "ContactCard/set":
			result["created"] = map[string]any{"card": map[string]any{"id": "fixture-contact"}}
		case "Calendar/set":
			subscribed = true
			result["updated"] = map[string]any{"calendar": nil}
		case "Calendar/get":
			result["list"] = []any{map[string]any{"id": "calendar", "name": "Calendar", "isSubscribed": subscribed, "myRights": map[string]any{"mayReadItems": true, "mayRSVP": true}}}
		case "CalendarEvent/get":
			result["list"] = []any{map[string]any{"id": id, "title": "Fixture invitation", "calendarIds": map[string]any{"calendar": true}, "isDraft": false, "participants": map[string]any{"attendee": map[string]any{"calendarAddress": "mailto:alice@example.test", "participationStatus": participation, "roles": map[string]any{"attendee": true}}}}}
		case "Email/set":
			result["created"] = map[string]any{"message": map[string]any{"id": "fixture-email"}}
		case "EmailSubmission/set":
			result["created"] = map[string]any{"submission": map[string]any{"id": "fixture-submission"}}
		case "CalendarEvent/set":
			changes := collaborationMap(args["update"])
			for event, raw := range changes {
				for field, value := range collaborationMap(raw) {
					if strings.HasSuffix(field, "/participationStatus") {
						participation, _ = value.(string)
					}
				}
				result["updated"] = map[string]any{event: nil}
			}
			result["newState"] = "fixture-state"
		case "x:Domain/get":
			result["list"] = []any{map[string]any{"id": id, "name": "example.test"}}
		case "x:Account/query":
			result["ids"] = []any{}
		case "x:Account/get":
			result["list"] = []any{}
			if ids, ok := args["ids"].([]any); ok && len(ids) > 0 {
				result["list"] = []any{map[string]any{"id": id, "name": accountName, "domainId": "domain", "description": description, "usedDiskQuota": float64(0), "quotas": map[string]any{}}}
			}
		case "x:Account/set":
			if raw := collaborationMap(collaborationMap(args["create"])["user"]); len(raw) > 0 {
				accountExists = true
				_ = accountExists
				accountName = collaborationString(raw, "name")
				description = collaborationString(raw, "description")
				result["created"] = map[string]any{"user": map[string]any{"id": "fixture-account"}}
			} else {
				for key, patch := range collaborationMap(args["update"]) {
					if text, ok := collaborationMap(patch)["description"].(string); ok {
						description = text
					}
					result["updated"] = map[string]any{key: nil}
				}
			}
		case "x:Domain/set":
			for key := range collaborationMap(args["update"]) {
				result["updated"] = map[string]any{key: nil}
			}
		default:
			writeJSON(w, 200, map[string]any{"methodResponses": []any{[]any{"error", map[string]any{"type": "unknownMethod"}, tag}}})
			return
		}
		writeJSON(w, 200, map[string]any{"methodResponses": []any{[]any{method, result, tag}}})
	}))
	defer provider.Close()
	handler := Handler{Origin: provider.URL, Journal: newJournal(), Resolve: func(ctx context.Context, r *http.Request, connection string) (Principal, Access, error) {
		if r.Header.Get("Authorization") != "Bearer fixture-caller" {
			return Principal{}, Access{}, errors.New("denied")
		}
		return Principal{Tenant: "org", Subject: "alice"}, Access{Tenant: "org", Subject: "alice", AccountID: "acct", CredentialRef: "credential://fixture", Bearer: "native-fixture-secret", ExpiresAt: time.Now().Add(time.Hour), Scopes: []string{"mail.read", "mail.send", "calendar.read", "calendar.respond", "contacts.read", "contacts.write", "calendar.subscribe", "files.read", "admin.manage"}, FileRoots: []string{"/dav/file/alice/"}}, nil
	}, Management: func(context.Context, Principal, string) bool { return true }, ManagementDomains: func(context.Context, Principal, string) []string { return []string{"domain"} }}
	api := httptest.NewServer(handler)
	defer api.Close()
	if err := os.WriteFile(ready, []byte(fmt.Sprintf(`{"url":%q}`, api.URL)), 0600); err != nil {
		t.Fatal(err)
	}
	select {
	case <-time.After(20 * time.Minute):
		t.Fatal("fixture timed out")
	}
}
