package main

import (
	"context"
	"crypto/sha256"
	"encoding/base64"
	"encoding/json"
	"errors"
	"fmt"
	"io"
	"net/http"
	"net/http/httptest"
	"net/url"
	"strings"
	"sync/atomic"
	"testing"
	"time"

	eighti "github.com/8iops/agent-gitops/runtime/8i"
)

const user = "afe31234-0000-4000-8000-000000000001"
const origin = "https://portal.example"

type auth struct{}

func (auth) Authenticate(_ context.Context, token string) (eighti.Principal, error) {
	p := eighti.Principal{Subject: user, Role: "admin", Organization: "re8ch"}
	switch token {
	case "good":
	case "tenant":
		p.Organization = "admin"
	case "role":
		p.Role = "viewer"
	case "other":
		p.Subject = "other"
	default:
		return p, errors.New("denied")
	}
	return p, nil
}

type route func(*http.Request) (*http.Response, error)

func (f route) RoundTrip(r *http.Request) (*http.Response, error) { return f(r) }
func reply(body string) *http.Response {
	w := httptest.NewRecorder()
	w.Write([]byte(body))
	return w.Result()
}
func fixture(t *testing.T, rt route) *portal {
	t.Helper()
	p, err := newPortal(config{origin, "test", user, "re8ch-default", "wed2c:a:re8ch-merchant,wed2c:b,jd:a"}, auth{}, func(host string) http.RoundTripper {
		if !strings.HasPrefix(host, "merchant-") || !strings.HasSuffix(host, ".re8ch.com") {
			t.Fatal("invalid SNI")
		}
		return rt
	})
	if err != nil {
		t.Fatal(err)
	}
	return p
}

const signIn = "https://auth.re8ch.com/?authorization_id=abc-123_DEF"

func TestRejectAuthorizationRedirect(t *testing.T) {
	for _, tc := range []struct {
		status    int
		locations []string
	}{
		{0, nil}, {200, []string{signIn}}, {301, []string{signIn}}, {307, []string{signIn}},
		{302, nil}, {302, []string{signIn, signIn}},
		{302, []string{"https://auth.re8ch.com.evil.example/?authorization_id=abc"}},
		{302, []string{"https://evil@auth.re8ch.com/?authorization_id=abc"}},
		{302, []string{"http://auth.re8ch.com/?authorization_id=abc"}},
		{302, []string{"/?authorization_id=abc"}},
		{302, []string{"https://auth.re8ch.com/?authorization_id="}},
		{302, []string{signIn + "#fragment"}}, {302, []string{signIn + "&next=elsewhere"}},
		{302, []string{signIn + "%26next=elsewhere"}},
	} {
		p := fixture(t, nil)
		calls := 0
		p.identity.Transport = route(func(r *http.Request) (*http.Response, error) {
			calls++
			if calls > 1 || tc.status == 0 {
				return nil, errors.New("private query")
			}
			w := httptest.NewRecorder()
			w.Header()["Location"] = tc.locations
			w.WriteHeader(tc.status)
			w.WriteString("private body")
			return w.Result(), nil
		})
		w := httptest.NewRecorder()
		p.handler().ServeHTTP(w, httptest.NewRequest("GET", origin+"/login/start", nil))
		if calls != 1 || w.Code != 502 || len(w.Result().Cookies()) != 0 || w.Header().Get("Location") != "" || w.Body.Len() != 0 {
			t.Fatalf("unsafe response for %+v", tc)
		}
	}
}

func TestPKCE(t *testing.T) {
	p := fixture(t, nil)
	h := p.handler()
	w := httptest.NewRecorder()
	r := httptest.NewRequest("GET", origin+"/login/start", nil)
	r.Host = "other.invalid"
	r.Header.Set("Authorization", "Bearer private")
	r.Header.Set("Cookie", "private=secret")
	var q url.Values
	p.identity.Transport = route(func(req *http.Request) (*http.Response, error) {
		if req.Method != "GET" || strings.Split(req.URL.String(), "?")[0] != issuer+"/oauth/authorize" || req.Header.Get("Authorization") != "" || req.Header.Get("Cookie") != "" {
			t.Fatal("invalid authorization request")
		}
		q = req.URL.Query()
		resp := httptest.NewRecorder()
		resp.Header().Set("Location", signIn)
		resp.Header().Set("Set-Cookie", "upstream=hidden")
		resp.WriteHeader(302)
		return resp.Result(), nil
	})
	h.ServeHTTP(w, r)
	if w.Code != 302 || w.Header().Get("Location") != signIn || len(w.Result().Cookies()) != 1 || w.Body.Len() != 0 || q.Get("redirect_uri") != origin+loginRedirect || q.Get("code_challenge_method") != "S256" {
		t.Fatal("wrong redirect")
	}
	proof := w.Result().Cookies()[0]
	if !proof.Secure || !proof.HttpOnly || proof.SameSite != http.SameSiteLaxMode {
		t.Fatal("insecure proof cookie")
	}
	p.identity.Transport = route(func(r *http.Request) (*http.Response, error) {
		if r.URL.String() != issuer+"/oauth/token?grant_type=authorization_code" {
			t.Fatal("bad issuer")
		}
		if err := r.ParseForm(); err != nil {
			t.Fatal(err)
		}
		sum := sha256.Sum256([]byte(r.PostForm.Get("code_verifier")))
		if base64.RawURLEncoding.EncodeToString(sum[:]) != q.Get("code_challenge") {
			t.Fatal("PKCE failed")
		}
		return reply(`{"access_token":"good","refresh_token":"hidden"}`), nil
	})
	for _, state := range []string{"invalid", q.Get("state")} {
		w = httptest.NewRecorder()
		r = httptest.NewRequest("GET", origin+loginRedirect+"?code=code&state="+state, nil)
		r.AddCookie(proof)
		h.ServeHTTP(w, r)
		if state == "invalid" {
			if w.Code != 400 {
				t.Fatal("accepted state mismatch")
			}
			continue
		}
		if w.Code != 303 || w.Header().Get("Location") != "/" {
			t.Fatal(w.Code)
		}
		c := w.Result().Cookies()[1]
		if !c.HttpOnly || !c.Secure || !nonce.MatchString(c.Value) || !p.live(c.Value) || strings.Contains(w.Body.String(), "hidden") {
			t.Fatal("session protection")
		}
	}
}
func post(h http.Handler, path, session, token, raw string) *httptest.ResponseRecorder {
	r := httptest.NewRequest("POST", origin+path, strings.NewReader(raw))
	r.Header.Set("Content-Type", "application/json")
	r.Header.Set("Accept", "application/json, text/event-stream")
	r.Header.Set("Origin", origin)
	r.Header.Set("X-Merchant-UI", "1")
	if session != "" {
		r.AddCookie(cookie(sessionCookie, session, 100))
	}
	if token != "" {
		r.Header.Set("Authorization", "Bearer "+token)
	}
	w := httptest.NewRecorder()
	h.ServeHTTP(w, r)
	return w
}
func rpc(h http.Handler, action, args string) *httptest.ResponseRecorder {
	return post(h, "/mcp", "", "good", fmt.Sprintf(`{"jsonrpc":"2.0","id":1,"method":"tools/call","params":{"name":"merchant_%s","arguments":%s}}`, action, args))
}
func TestIsolation(t *testing.T) {
	var requests atomic.Int32
	p := fixture(t, func(r *http.Request) (*http.Response, error) {
		requests.Add(1)
		if r.Header.Get("Authorization") != "" || r.Header.Get("Cookie") != "" || r.URL.Scheme != "https" {
			t.Fatal("credential forwarding")
		}
		if r.URL.Host == "merchant-wed2c-b.re8ch-default.svc.cluster.local:8787" {
			return reply(`{"workspace":"B","platform":"wed2c","ready":"complete","page":"home"}`), nil
		}
		if r.URL.Host != "merchant-wed2c-a.re8ch-merchant.svc.cluster.local:8787" {
			t.Fatal(r.URL.Host)
		}
		switch r.URL.Path {
		case "/operator/take", "/operator/resume":
			return reply(`{}`), nil
		case "/operator/view":
			return reply(`{"manual":true,"data":"/9j//9k=","w":1280,"h":720,"site":"merchant.example","cookie":"do-not-forward"}`), nil
		case "/agent/open":
			b, _ := io.ReadAll(r.Body)
			if string(b) != `{"page":"orders"}` {
				t.Fatal("bad page")
			}
			return reply(`{"workspace":"A","platform":"wed2c","ready":"complete","page":"orders","data":"do-not-forward","input":"do-not-forward"}`), nil
		default:
			t.Fatal("unexpected operation")
		}
		return nil, nil
	})
	p.sessions["owner"] = session{"good", time.Now().Add(time.Minute)}
	p.sessions["other"] = session{"good", time.Now().Add(time.Minute)}
	h := p.handler()
	a := `{"workspace":"wed2c:a"}`
	const list = `{"jsonrpc":"2.0","id":1,"method":"tools/list"}`
	for _, tok := range []string{"tenant", "other", "role", "invalid", ""} {
		if post(h, "/mcp", "owner", tok, list).Code != 401 {
			t.Fatal("unauthorized agent")
		}
	}
	if w := post(h, "/mcp", "", "good", list); w.Code != 200 || strings.Contains(w.Body.String(), "take") || !strings.Contains(w.Body.String(), "merchant_open") {
		t.Fatal(w.Body.String())
	}
	if post(h, "/operator/take", "", "good", a).Code != 403 {
		t.Fatal("agent controlled portal")
	}
	if post(h, "/operator/view", "owner", "", a).Code != 409 {
		t.Fatal("view without takeover")
	}
	for _, args := range []string{`{"workspace":"wed2c:c"}`, `{"workspace":"jd:a","page":"orders"}`, `{"workspace":"wed2c:a","url":"https://untrusted"}`, `{"workspace":"wed2c:a","page":"https://untrusted"}`} {
		rpc(h, "open", args)
	}
	if requests.Load() != 0 {
		t.Fatal("invalid request reached a workspace")
	}
	op := func(action string) *httptest.ResponseRecorder { return post(h, "/operator/"+action, "owner", "", a) }
	if w := op("take"); w.Code != 200 {
		t.Fatal(w.Code)
	}
	if post(h, "/operator/resume", "other", "", a).Code != 409 {
		t.Fatal("other session unlocked")
	}
	if w := op("view"); w.Code != 200 || strings.Contains(w.Body.String(), "do-not-forward") {
		t.Fatal(w.Code)
	}
	if w := rpc(h, "observe", a); !strings.Contains(w.Body.String(), `"isError":true`) {
		t.Fatal(w.Body.String())
	}
	if w := rpc(h, "observe", `{"workspace":"wed2c:b"}`); !strings.Contains(w.Body.String(), `"ready":"complete"`) {
		t.Fatal(w.Body.String())
	}
	if w := op("resume"); w.Code != 200 {
		t.Fatal(w.Code)
	}
	w := rpc(h, "open", `{"workspace":"wed2c:a","page":"orders"}`)
	if !json.Valid(w.Body.Bytes()) || !strings.Contains(w.Body.String(), `"page":"orders"`) || strings.Contains(w.Body.String(), "do-not-forward") {
		t.Fatal(w.Body.String())
	}
	if op("logout").Code != 204 || p.live("owner") {
		t.Fatal("session survived logout")
	}
}
func TestTakeDuringAgent(t *testing.T) {
	start, finish := make(chan struct{}), make(chan struct{})
	p := fixture(t, func(r *http.Request) (*http.Response, error) {
		if r.URL.Path == "/agent/observe" {
			close(start)
			<-finish
			return reply(`{"platform":"jd","workspace":"A","page":"home","ready":"complete"}`), nil
		}
		return reply(`{}`), nil
	})
	w := p.targets["jd:a"]
	done := make(chan error)
	go func() { _, err := w.agentCall(context.Background(), "observe", ""); done <- err }()
	<-start
	_, err := w.manualCall(context.Background(), "take", "owner", map[string]any{}, func(id string) bool { return id == "owner" })
	close(finish)
	if err != nil || <-done != blocked {
		t.Fatal("takeover failed to suppress pending action")
	}
}
