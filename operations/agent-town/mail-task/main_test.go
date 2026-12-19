package main

import (
	"encoding/json"
	"io"
	"net/http"
	"os"
	"path/filepath"
	"strings"
	"testing"
	"time"
)

func TestBoundedRecipients(t *testing.T) {
	x := Task{Agent: policy.Peers[0], TaskRef: "issue-triage-740", To: []string{policy.ReportOwner + suffix}, Subject: "Task report", Text: "Evidence only"}
	for _, sender := range policy.Peers {
		x.Agent = sender
		if err := validTask(x); err != nil {
			t.Fatalf("report from %s: %v", sender, err)
		}
	}
	for _, bad := range []string{"outside@invalid", x.Agent + suffix, policy.ReportOwner + suffix + "\r\nBcc:outside@example.com"} {
		x.To = []string{bad}
		if validTask(x) == nil {
			t.Fatal("unbounded recipient accepted")
		}
	}
}
func TestExactPublicDeadline(t *testing.T) {
	now := time.Now()
	x := Endpoint{Hostname: policy.Host, Port: 443, Addresses: []string{"8.8.8.8"}, ExpiresAt: now.Add(time.Minute)}
	if _, e := transport(x, now); e != nil {
		t.Fatal(e)
	}
	for _, ip := range []string{"127.0.0.1", "10.0.0.1", "169.254.169.254", "::1"} {
		x.Addresses = []string{ip}
		if _, e := transport(x, now); e == nil {
			t.Fatal("private destination accepted")
		}
	}
	x.Addresses = []string{"8.8.8.8"}
	for _, expiry := range []time.Time{now.Add(-time.Second), now.Add(121 * time.Second)} {
		x.ExpiresAt = expiry
		if _, e := transport(x, now); e == nil {
			t.Fatal("unbounded deadline accepted")
		}
	}
}
func TestPrivateCustodyRejectsSymlinkAndPermissions(t *testing.T) {
	dir := t.TempDir()
	p := filepath.Join(dir, "credential")
	if e := os.WriteFile(p, []byte(`{"Username":"one@example.org"}`), 0644); e != nil {
		t.Fatal(e)
	}
	var c Credential
	if privateJSON(p, &c) == nil {
		t.Fatal("public credential accepted")
	}
	os.Chmod(p, 0600)
	if e := privateJSON(p, &c); e != nil {
		t.Fatal(e)
	}
	link := filepath.Join(dir, "link")
	os.Symlink(p, link)
	if privateJSON(link, &c) == nil {
		t.Fatal("symlink accepted")
	}
}

type roundTrip func(*http.Request) (*http.Response, error)

func (f roundTrip) RoundTrip(r *http.Request) (*http.Response, error) { return f(r) }
func TestUnknownSubmissionNeverResends(t *testing.T) {
	calls := []string{}
	c := client{api: origin + "/jmap", account: "owned", http: &http.Client{Transport: roundTrip(func(r *http.Request) (*http.Response, error) {
		var input map[string]any
		json.NewDecoder(r.Body).Decode(&input)
		rows := input["methodCalls"].([]any)
		method := rows[0].([]any)[0].(string)
		calls = append(calls, method)
		if method != "Email/query" && method != "EmailSubmission/query" {
			t.Fatalf("unexpected write %s", method)
		}
		body := `{"methodResponses":[["` + method + `",{"ids":[]},"task"]]}`
		return &http.Response{StatusCode: 200, Body: io.NopCloser(strings.NewReader(body)), Header: http.Header{}}, nil
	})}}
	r := Receipt{State: "submission-attempted", EmailID: "original", MessageID: "<town-marker@example.org>"}
	e := c.deliver(Task{}, &r, filepath.Join(t.TempDir(), "receipt"))
	if e == nil || !strings.Contains(e.Error(), "no automatic resend") {
		t.Fatalf("unknown result was not retained: %v", e)
	}
	if len(calls) != 2 {
		t.Fatalf("unexpected calls %v", calls)
	}
}

func TestCustomerProfile(t *testing.T) {
	const profile = `{"host":"jmap.example.org","domain":"example.net","reportOwner":"reports","peers":["one","two"]}`
	p, err := parseProfile([]byte(profile))
	if err != nil || !p.allowed["two"] || p.allowed["reports"] {
		t.Fatal("independent customer rejected")
	}
	for _, bad := range []string{"127.0.0.1", "evil.example.org/path", "user@host.example", "host.example:443", "*.example.org"} {
		if _, err := parseProfile([]byte(strings.Replace(profile, "jmap.example.org", bad, 1))); err == nil {
			t.Fatal("invalid origin accepted")
		}
	}
	other := "not-" + policy.Host
	x := Endpoint{Hostname: other, Port: 443, Addresses: []string{"8.8.8.8"}, ExpiresAt: time.Now().Add(time.Minute)}
	if _, err := transport(x, time.Now()); err == nil {
		t.Fatal("task changed reviewed origin")
	}
}
