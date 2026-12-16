package main

import (
	"encoding/json"
	"io"
	"net/http"
	"net/http/httptest"
	"reflect"
	"strings"
	"testing"
	"time"
)

func TestGuestReader(t *testing.T) {
	for _, mode := range []string{"issue", "comment", "wrong-repo", "wrong-installation", "suspended", "wrong-app", "permission", "multiple", "pr", "wrong-parent", "wrong-comment", "expired", "changed", "header", "other", "post", "query"} {
		t.Run(mode, func(t *testing.T) {
			p := guestPolicy{guestBinding{"town-test-courier", "11111111-1111-1111-1111-111111111111", "22222222-2222-2222-2222-222222222222", 6221064, 7}, 1, 2, 3, time.Now().Add(time.Minute)}
			if mode == "expired" {
				p.Expires = time.Now().Add(-time.Minute)
			}
			calls, minted, revoked := 0, 0, 0
			g := github{&http.Client{Transport: transport(func(r *http.Request) (*http.Response, error) {
				calls++
				if r.URL.Host != "api.github.com" || r.URL.Scheme != "https" {
					t.Fatal("escaped upstream")
				}
				auth := "Bearer fixture-installation"
				code := 200
				body := ""
				switch r.Method + " " + r.URL.Path {
				case "GET " + guestRepo + "/installation":
					auth = "Bearer fixture-signed"
					body = `{"app_id":6221064,"id":7,"account":{"type":"Organization","id":1,"login":"8iops"},"permissions":{"issues":"write"},"repository_selection":"selected","suspended_at":null}`
					switch mode {
					case "wrong-installation":
						body = strings.Replace(body, `"id":7`, `"id":8`, 1)
					case "wrong-app":
						body = strings.Replace(body, "6221064", "6221069", 1)
					case "suspended":
						body = strings.Replace(body, "null", `"suspended"`, 1)
					}
				case "POST /app/installations/7/access_tokens":
					auth = "Bearer fixture-signed"
					var scope any
					if json.NewDecoder(r.Body).Decode(&scope) != nil || !reflect.DeepEqual(scope, map[string]any{"repository_ids": []any{float64(2)}, "permissions": map[string]any{"issues": "read"}}) {
						t.Fatal("scope drift")
					}
					minted++
					body = `{"token":"fixture-installation","permissions":{"issues":"read","metadata":"read"},"repositories":[{"id":2}]}`
					if mode == "permission" {
						body = strings.Replace(body, "read", "write", 1)
					}
					if mode == "multiple" {
						body = strings.Replace(body, `{"id":2}`, `{"id":2},{"id":3}`, 1)
					}
				case "GET " + guestRepo:
					body = `{"id":2,"owner":{"id":1},"full_name":"8iops/agent-gitops"}`
					if mode == "wrong-repo" {
						body = strings.Replace(body, "2", "5", 1)
					}
				case "GET " + guestIssue:
					body = `{"id":3,"number":999,"html_url":"` + guestPage + `","body":"fixture issue"}`
					if mode == "pr" {
						body = strings.Replace(body, `"number"`, `"pull_request":{},"number"`, 1)
					}
				case "GET " + guestRepo + "/issues/comments/77":
					body = `{"id":77,"html_url":"` + guestPage + `#issuecomment-77","issue_url":"https://api.github.com` + guestIssue + `","body":"fixture comment"}`
					if mode == "wrong-parent" {
						body = strings.Replace(body, "/repos/8iops", "/repos/other", 1)
					}
					if mode == "wrong-comment" {
						body = strings.Replace(body, "77", "78", 1)
					}
				case "DELETE /installation/token":
					revoked++
					code = 204
				default:
					t.Fatal("unexpected upstream request")
				}
				if r.Header.Get("Authorization") != auth {
					t.Fatal("credential confused")
				}
				return &http.Response{StatusCode: code, Body: io.NopCloser(strings.NewReader(body))}, nil
			})}}
			reader := guestReader{g, func() (guestPolicy, error) {
				v := p
				if mode == "changed" && calls > 0 {
					v.Binding.Installation++
				}
				return v, nil
			}, func(id int64) (string, error) {
				if id != 6221064 {
					t.Fatal("wrong signer")
				}
				return "fixture-signed", nil
			}}
			req := httptest.NewRequest("GET", guestRepo+"/issues/comments/77", nil)
			req.Host = "installation"
			switch mode {
			case "issue":
				req.URL.Path = guestIssue
			case "header":
				req.Header.Set("Authorization", "Bearer untrusted")
			case "post":
				req.Method = "POST"
			case "query":
				req.URL.RawQuery = "foo=bar"
			case "other":
				req.URL.Path = guestRepo + "/issues/1000"
			}
			w := httptest.NewRecorder()
			reader.ServeHTTP(w, req)
			if minted != revoked || minted > 1 {
				t.Fatal("token lifecycle")
			}
			if mode == "issue" || mode == "comment" {
				var out struct {
					Binding  guestBinding
					Resource guestResource
				}
				if w.Code != 200 || json.Unmarshal(w.Body.Bytes(), &out) != nil || out.Binding != p.Binding || out.Resource.Body != "fixture "+mode || strings.Contains(w.Body.String(), "fixture-installation") {
					t.Fatal("invalid guest response")
				}
			} else if w.Code != 403 || w.Body.Len() != 0 {
				t.Fatal("expected closed denial")
			}
			switch mode {
			case "expired", "post", "header", "query", "other":
				if calls != 0 {
					t.Fatal("invalid request reached GitHub")
				}
			}
		})
	}
}
