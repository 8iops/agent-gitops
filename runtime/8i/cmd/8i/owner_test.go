package main

import (
	"context"
	"encoding/json"
	eighti "github.com/8iops/agent-gitops/runtime/8i"
	"io"
	"net/http"
	"net/http/httptest"
	"net/url"
	"regexp"
	"strings"
	"testing"
)

type ownerAuth struct{ actor eighti.Principal }

func (a *ownerAuth) Authenticate(_ context.Context, _ string) (eighti.Principal, error) {
	return a.actor, nil
}

type ownerRoundTrip func(*http.Request) (*http.Response, error)

func (f ownerRoundTrip) RoundTrip(r *http.Request) (*http.Response, error) { return f(r) }

func TestOwnerAuthorization(t *testing.T) {
	const user = "01234567-1234-4123-8123-012345678911"
	const actor = "01234567-1234-4123-8123-012345678922"
	const runtime = "01234567-1234-4123-8123-012345678933"
	const email = "fixture@re8ch.com"
	auth := &ownerAuth{eighti.Principal{Subject: actor, Organization: "admin", Role: "admin"}}
	hubRole := "owner"
	var calls []ownerTarget
	var tokens int
	old := http.DefaultTransport
	defer func() { http.DefaultTransport = old }()
	http.DefaultTransport = ownerRoundTrip(func(r *http.Request) (*http.Response, error) {
		var body string
		switch r.URL.String() {
		case ownerIssuer + "/oauth/token?grant_type=authorization_code":
			tokens++
			if len(r.PostFormValue("code_verifier")) != 43 {
				t.Fatal("missing verifier")
			}
			body = `{"access_token":"fixture-bearer"}`
		case ownerRPC:
			body = `{"platformAdmin":true,"organizations":[{"tenantRef":"admin","kind":"system","role":"` + hubRole + `"}]}`
		case ownerGrant:
			var args map[string]string
			if json.NewDecoder(r.Body).Decode(&args) != nil || args["p_runtime"] != runtime || args["p_subject"] != user || args["p_sandbox"] != calls[0].Sandbox || args["p_tenant"] != "re8ch" {
				t.Fatal("wrong grant")
			}
			data, _ := json.Marshal(map[string]string{"authorizationId": runtime, "userId": user, "runtimeUID": runtime, "providerSandboxId": calls[0].Sandbox, "organizationRef": "re8ch", "purpose": "tenant-agent", "standingGrantUntil": args["p_until"], "expiresAt": args["p_until"]})
			body = string(data)
		case ownerBootstrap:
			var x ownerTarget
			if json.NewDecoder(r.Body).Decode(&x) != nil || r.Header.Get("Authorization") != "Bearer fixture-bearer" {
				t.Fatal("invalid request")
			}
			calls = append(calls, x)
			state := "planned"
			if x.Apply {
				state = "sealed"
			}
			body = `{"state":"` + state + `","planHash":"` + strings.Repeat("a", 64) + `","expiresAt":"2099-01-01T00:00:00Z"}`
		default:
			t.Fatal("unexpected endpoint")
		}
		return &http.Response{StatusCode: 200, Body: io.NopCloser(strings.NewReader(body))}, nil
	})
	h := ownerEntry(http.NotFoundHandler(), auth, ownerIssuer, "01234567-1234-4123-8123-012345678944", ownerOrigin)
	var cookie *http.Cookie
	invoke := func(path string, values url.Values, origin string, want int) *httptest.ResponseRecorder {
		method := "GET"
		if values != nil {
			method = "POST"
		}
		r := httptest.NewRequest(method, ownerOrigin+path, strings.NewReader(values.Encode()))
		r.Header.Set("Content-Type", "application/x-www-form-urlencoded")
		r.Header.Set("Origin", origin)
		if cookie != nil {
			r.AddCookie(cookie)
		}
		w := httptest.NewRecorder()
		h.ServeHTTP(w, r)
		if w.Code != want {
			t.Fatalf("status %d want %d", w.Code, want)
		}
		for _, c := range w.Result().Cookies() {
			if c.Name == ownerCookie {
				if !c.Secure || !c.HttpOnly || c.SameSite != http.SameSiteLaxMode {
					t.Fatal("cookie boundary")
				}
				cookie = c
			}
		}
		for _, private := range []string{email, actor, user, runtime, "fixture-bearer"} {
			if strings.Contains(w.Body.String(), private) {
				t.Fatal("private result")
			}
		}
		return w
	}
	callback := func(w *httptest.ResponseRecorder) string {
		loc, e := w.Result().Location()
		if e != nil || loc.Query().Get("code_challenge_method") != "S256" {
			t.Fatal("missing PKCE")
		}
		return "/login/callback?code=fixture&state=" + loc.Query().Get("state")
	}
	nonce := func(w *httptest.ResponseRecorder) string {
		return regexp.MustCompile(`name="nonce" value="([^"]+)"`).FindStringSubmatch(w.Body.String())[1]
	}
	start := func() string { return callback(invoke("/owner", nil, "", 303)) }
	invoke("/login/callback?code=fixture&state=directory", nil, "", 404)
	auth.actor.Organization = "re8ch"
	invoke(start(), nil, "", 403)
	auth.actor.Organization = "admin"
	hubRole = "admin"
	invoke(start(), nil, "", 403)
	hubRole = "owner"
	fields := url.Values{"user": {user}, "runtime": {runtime}, "email": {email}, "sandbox": {strings.Repeat("a", 32)}, "action": {"plan"}}
	fields.Set("nonce", nonce(invoke(start(), nil, "", 200)))
	invoke("/owner", fields, "https://other.example", 403)
	fields.Set("user", actor)
	invoke("/owner", fields, ownerOrigin, 400)
	fields.Set("user", user)
	fields.Set("nonce", nonce(invoke(start(), nil, "", 200)))
	plan := callback(invoke("/owner", fields, ownerOrigin, 303))
	auth.actor.Subject = runtime
	invoke(plan, nil, "", 403)
	auth.actor.Subject = actor
	if len(calls) != 0 {
		t.Fatal("unauthorized call")
	}
	fields.Set("nonce", nonce(invoke(start(), nil, "", 200)))
	plan = callback(invoke("/owner", fields, ownerOrigin, 303))
	n := nonce(invoke(plan, nil, "", 200))
	invoke(plan, nil, "", 403)
	confirm := url.Values{"nonce": {n}, "action": {"apply"}}
	final := callback(invoke("/owner", confirm, ownerOrigin, 303))
	if len(calls) != 1 || calls[0].Apply {
		t.Fatal("premature apply")
	}
	g := nonce(invoke(final, nil, "", 200))
	invoke(final, nil, "", 403)
	if len(calls) != 2 || tokens != 8 || calls[0].Tenant != "re8ch" || calls[0].Method != "one-time-link" || !calls[0].Managed || calls[0].Key == "" {
		t.Fatal("incorrect bootstrap sequence")
	}
	expected := calls[0]
	expected.Apply = true
	expected.Hash = strings.Repeat("a", 64)
	if calls[1] != expected {
		t.Fatal("target changed")
	}
	grant := callback(invoke("/owner", url.Values{"nonce": {g}, "action": {"grant"}}, ownerOrigin, 303))
	invoke(grant, nil, "", 200)
	invoke(grant, nil, "", 403)
}
