package main

import (
	"crypto/sha256"
	"encoding/base64"
	"net/http"
	"net/http/httptest"
	"strings"
	"testing"
)

func TestBrowserLogin(t *testing.T) {
	const origin = "https://directory.example"
	var challenge string
	want := "/v1/agents"
	calls := 0
	issuer := httptest.NewTLSServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		v := sha256.Sum256([]byte(r.PostFormValue("code_verifier")))
		if r.URL.Path != "/auth/v1/oauth/token" || r.FormValue("code") != "issued-code" || r.FormValue("client_id") != "client" || r.FormValue("redirect_uri") != origin+"/login/callback" || base64.RawURLEncoding.EncodeToString(v[:]) != challenge {
			t.Error("invalid PKCE exchange")
		}
		w.Write([]byte(`{"access_token":"access-fixture","refresh_token":"private-fixture"}`))
	}))
	defer issuer.Close()
	old := http.DefaultTransport
	http.DefaultTransport = issuer.Client().Transport
	defer func() { http.DefaultTransport = old }()
	api := http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		calls++
		if r.URL.RequestURI() != want || r.Header.Get("Authorization") != "Bearer access-fixture" || r.Header.Get("Cookie") != "" {
			t.Error("wrong identity transport")
		}
		w.WriteHeader(403)
	})
	request := func(h http.Handler, target string, cookie *http.Cookie) *httptest.ResponseRecorder {
		r := httptest.NewRequest("GET", target, nil)
		if cookie != nil {
			r.AddCookie(cookie)
		}
		w := httptest.NewRecorder()
		h.ServeHTTP(w, r)
		return w
	}
	disabled := loginHandler(api, issuer.URL+"/auth/v1", "", origin)
	if w := request(disabled, origin+"/", nil); w.Code != 200 || strings.Contains(w.Body.String(), "/login/start") {
		t.Fatal("unregistered login advertised")
	}
	if request(disabled, origin+"/login/start", nil).Code != 503 {
		t.Fatal("unregistered client")
	}
	h := loginHandler(api, issuer.URL+"/auth/v1", "client", origin)
	if request(h, "https://different.example/login/start", nil).Code != 503 {
		t.Fatal("untrusted host")
	}
	w := request(h, origin+"/login/start", nil)
	dest, err := w.Result().Location()
	if err != nil {
		t.Fatal(err)
	}
	q := dest.Query()
	challenge = q.Get("code_challenge")
	cookie := w.Result().Cookies()[0]
	if !cookie.Secure || !cookie.HttpOnly || cookie.MaxAge != 300 || q.Get("code_challenge_method") != "S256" || dest.Path != "/auth/v1/oauth/authorize" || q.Get("redirect_uri") != origin+"/login/callback" {
		t.Fatal("invalid authorization request")
	}
	callback := origin + "/login/callback?code=issued-code&state="
	for _, value := range []string{"", "wrong", q.Get("state") + "&state=other", q.Get("state") + "&error=denied"} {
		if request(h, callback+value, cookie).Code != 400 {
			t.Fatal("invalid state accepted")
		}
	}
	w = request(h, callback+q.Get("state"), cookie)
	if calls != 1 || w.Code != 403 || w.Result().Cookies()[0].MaxAge != -1 || w.Header().Get("Cache-Control") != "no-store" || strings.Contains(w.Body.String(), "fixture") {
		t.Fatal("organization denial not preserved")
	}

	want = "/v1/catalog"
	w = request(h, origin+"/login/catalog", nil)
	dest, err = w.Result().Location()
	if err != nil {
		t.Fatal(err)
	}
	q = dest.Query()
	cookie = w.Result().Cookies()[0]
	challenge = q.Get("code_challenge")
	if request(h, callback+strings.TrimPrefix(q.Get("state"), "catalog_"), cookie).Code != 400 {
		t.Fatal("changed read accepted")
	}
	if request(h, callback+q.Get("state"), cookie).Code != 403 || calls != 2 {
		t.Fatal("catalog membership check missing")
	}

	w = request(h, origin+"/login/hive", nil)
	dest, err = w.Result().Location()
	if err != nil {
		t.Fatal(err)
	}
	q = dest.Query()
	challenge = q.Get("code_challenge")
	w = request(h, callback+q.Get("state"), w.Result().Cookies()[0])
	if w.Code != 303 {
		t.Fatalf("hive login %d", w.Code)
	}
	var session *http.Cookie
	for _, c := range w.Result().Cookies() {
		if c.Name == hiveCookie {
			session = c
		}
	}
	if session == nil {
		t.Fatal("missing session")
	}
	w = request(h, origin+"/login/hive", session)
	if w.Code != 303 || w.Header().Get("Location") != "/hive/" {
		t.Fatal("repeated OAuth redirect")
	}
	if w = request(h, origin+"/login/hive/", nil); w.Header().Get("Location") != "/login/hive" {
		t.Fatal("trailing slash")
	}
}
