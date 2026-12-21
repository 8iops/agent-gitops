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
	}
}
