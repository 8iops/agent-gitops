package main

import (
	"net/http"
	"net/http/httptest"
	"strings"
	"testing"
)

func TestHiveSessionIsolation(t *testing.T) {
	const origin = "https://eighti.service.re8ch.com"
	s := hiveSessions{values: map[string]hiveSession{}}
	w := httptest.NewRecorder()
	s.start(w, httptest.NewRequest("GET", origin+"/login/callback", nil), "test-bearer")
	cookie := w.Result().Cookies()[0]
	if !cookie.Secure || !cookie.HttpOnly || strings.Contains(cookie.Value, "test-bearer") {
		t.Fatal("token custody")
	}
	next := http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		if r.Header.Get("Authorization") != "Bearer test-bearer" || r.URL.Path != "/v1/inbox/send" || r.Header.Get("Cookie") != "" {
			t.Fatal("wrong internal request")
		}
		w.WriteHeader(200)
	})
	for _, x := range []struct {
		path, from string
		code       int
	}{{"send", "https://8i.fyi", 403}, {"arbitrary", origin, 404}, {"select-re8ch", origin, 404}, {"send", origin, 200}, {"logout", origin, 204}, {"send", origin, 401}} {
		req := httptest.NewRequest("POST", origin+"/hive/api/"+x.path, strings.NewReader("{}"))
		req.AddCookie(cookie)
		req.Header.Set("Origin", x.from)
		req.Header.Set("X-8i-Hive", "1")
		w = httptest.NewRecorder()
		s.api(w, req, next, origin)
		if w.Code != x.code {
			t.Fatalf("%s got %d", x.path, w.Code)
		}
		// An open tab must learn about a new release even when its session ended with it.
		if len(hiveBuild) != 16 || w.Header().Get("X-8i-Hive-Build") != hiveBuild {
			t.Fatalf("%s does not name its release", x.path)
		}
	}
}

func TestHiveAcceptsTheTokenOfASite(t *testing.T) {
	const origin = "https://eighti.service.re8ch.com"
	s := hiveSessions{values: map[string]hiveSession{}}
	next := http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		if r.Header.Get("Authorization") != "Bearer site-token" || r.URL.Path != "/v1/inbox/send" {
			t.Fatal("wrong internal request")
		}
	})
	for _, x := range []struct {
		path, bearer, hive string
		code               int
	}{{"send", "Bearer site-token", "1", 200}, {"send", "Bearer site-token", "", 403}, {"arbitrary", "Bearer site-token", "1", 404}, {"send", "", "1", 403}, {"logout", "Bearer site-token", "1", 401}} {
		req := httptest.NewRequest("POST", origin+"/hive/api/"+x.path, strings.NewReader("{}"))
		req.Header.Set("Origin", "https://8i.fyi")
		req.Header.Set("Authorization", x.bearer)
		req.Header.Set("X-8i-Hive", x.hive)
		w := httptest.NewRecorder()
		s.api(w, req, next, origin)
		if w.Code != x.code {
			t.Fatalf("%v got %d", x, w.Code)
		}
	}
}

func TestHiveAssetsServeEveryScript(t *testing.T) {
	for name, cache := range map[string]string{"app.js": "no-store", "reply.js": "no-store", "marks.js": "no-store", "theme.js": "no-store", "comb.js": "no-store", "three.module.min.js": "public, max-age=604800", "three.core.min.js": "public, max-age=604800"} {
		w := httptest.NewRecorder()
		hiveAssets(w, httptest.NewRequest("GET", "/hive/"+name, nil))
		if w.Code != 200 || w.Header().Get("Content-Type") != "text/javascript; charset=utf-8" || w.Header().Get("Cache-Control") != cache {
			t.Fatalf("%s: %d %v", name, w.Code, w.Header())
		}
	}
	for name, typ := range map[string]string{"favicon.svg": "image/svg+xml", "apple-touch-icon.png": "image/png"} {
		w := httptest.NewRecorder()
		hiveAssets(w, httptest.NewRequest("GET", "/hive/"+name, nil))
		if w.Code != 200 || w.Header().Get("Content-Type") != typ {
			t.Fatalf("%s: %d %v", name, w.Code, w.Header())
		}
	}
	w := httptest.NewRecorder()
	hiveAssets(w, httptest.NewRequest("GET", "/hive/workspaces.json", nil))
	if w.Code != 404 {
		t.Fatal("unlisted asset served")
	}
}
