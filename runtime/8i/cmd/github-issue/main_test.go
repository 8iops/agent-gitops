package main

import (
	"context"
	"crypto/sha256"
	"fmt"
	"io"
	"net/http"
	"strings"
	"testing"

	eighti "github.com/8iops/agent-gitops/runtime/8i"
)

type verify func(context.Context, string) (eighti.Principal, error)

func (f verify) Authenticate(c context.Context, s string) (eighti.Principal, error) { return f(c, s) }

type transport func(*http.Request) (*http.Response, error)

func (f transport) RoundTrip(r *http.Request) (*http.Response, error) { return f(r) }
func fixture() policy {
	return policy{Tenant: "consumer", Subject: "test-user", Owner: "customer", Repo: "service", OrganizationID: 1, InstallationID: 2, RepositoryID: 3, IssueID: 4, Number: 5, CommentSHA256: fmt.Sprintf("%x", sha256.Sum256([]byte("approved")))}
}
func TestPolicy(t *testing.T) {
	p := fixture()
	for _, v := range []struct {
		subject, tenant, role, body string
		allow                       bool
	}{
		{"test-user", "consumer", "operator", "approved", true},
		{"test-user", "consumer", "viewer", "", true},
		{"test-user", "consumer", "viewer", "approved", false},
		{"test-user", "other", "admin", "approved", false},
		{"other", "consumer", "operator", "approved", false},
		{"test-user", "consumer", "admin", "changed", false},
	} {
		if (p.check(eighti.Principal{Subject: v.subject, Organization: v.tenant, Role: v.role}, v.body) == nil) != v.allow {
			t.Fatal(v)
		}
	}
}
func TestIssue(t *testing.T) {
	for _, mode := range []string{"ok", "pulsar", "redshift", "wrong-actor", "wrong-org", "expired", "wrong-repo", "read-only", "pr", "not-bot", "membership-removed", "read"} {
		t.Run(mode, func(t *testing.T) {
			calls, writes, revoked := 0, 0, 0
			auth := verify(func(context.Context, string) (eighti.Principal, error) {
				calls++
				if mode == "expired" || mode == "membership-removed" && calls > 1 {
					return eighti.Principal{}, denied
				}
				return eighti.Principal{Subject: "test-user", Organization: "consumer", Role: "operator"}, nil
			})
			g := github{&http.Client{Transport: transport(func(r *http.Request) (*http.Response, error) {
				var body string
				status := 200
				if r.URL.Host != "api.github.com" || r.URL.Scheme != "https" {
					t.Fatal("unexpected origin")
				}
				switch r.Method + " " + r.URL.Path {
				case "GET /repos/customer/service/installation":
					body = `{"app_id":6194883,"id":2,"account":{"id":1,"type":"Organization","login":"customer"},"repository_selection":"selected","permissions":{"issues":"write"}}`
					if mode == "pulsar" || mode == "wrong-actor" {
						body = strings.Replace(body, "6194883", "6197629", 1)
					}
					if mode == "redshift" {
						body = strings.Replace(body, "6194883", "6197635", 1)
					}
					if mode == "wrong-org" {
						body = strings.Replace(body, "customer", "elsewhere", 1)
					}
					if mode == "read-only" {
						body = strings.Replace(body, "write", "read", 1)
					}
				case "POST /app/installations/2/access_tokens":
					b, _ := io.ReadAll(r.Body)
					perm := "write"
					if mode == "read" {
						perm = "read"
					}
					if string(b) != fmt.Sprintf(`{"permissions":{"issues":"%s"},"repository_ids":[3]}`, perm) {
						t.Fatal("wrong scope")
					}
					body = fmt.Sprintf(`{"token":"fixture","permissions":{"issues":"%s"}}`, perm)
				case "GET /repos/customer/service":
					body = `{"id":3,"owner":{"id":1}}`
					if mode == "wrong-repo" {
						body = `{"id":9}`
					}
				case "GET /repos/customer/service/issues/5":
					body = `{"id":4,"number":5,"state":"open"}`
					if mode == "pr" {
						body = `{"id":4,"number":5,"state":"open","pull_request":{}}`
					}
				case "POST /repos/customer/service/issues/5/comments":
					writes++
					body = `{"id":6,"user":{"login":"8i-agent[bot]"},"body":"approved"}`
					if mode == "pulsar" || mode == "redshift" {
						body = strings.Replace(body, bot, mode+"-of-8i[bot]", 1)
					}
					if mode == "not-bot" {
						body = strings.Replace(body, bot, "personal", 1)
					}
				case "DELETE /installation/token":
					revoked++
					status = 204
				default:
					t.Fatal(r.URL.Path)
				}
				return &http.Response{StatusCode: status, Body: io.NopCloser(strings.NewReader(body))}, nil
			})}}
			comment := "approved"
			if mode == "read" {
				comment = ""
			}
			p := fixture()
			role := mode == "pulsar" || mode == "redshift"
			if role {
				p.App = mode + "-of-8i"
			}
			if mode == "wrong-actor" {
				p.App = "pulsar-of-8i"
			}
			_, err := g.run(context.Background(), auth, "session", p, comment, func() (string, error) {
				if mode == "expired" {
					t.Fatal("unexpected signing")
				}
				return "app", nil
			})
			if (err == nil) != (role || mode == "ok" || mode == "read") {
				t.Fatal(err)
			}
			if (writes == 1) != (role || mode == "wrong-actor" || mode == "ok" || mode == "not-bot") {
				t.Fatal("unexpected publication")
			}
			if (revoked == 1) != (mode != "expired" && mode != "wrong-org" && mode != "read-only") {
				t.Fatal("unexpected revocation")
			}
		})
	}
}
