package main

import (
	"crypto/rand"
	"embed"
	"encoding/base64"
	"net/http"
	"strings"
	"sync"
	"time"
)

//go:embed hive/*
var hiveFiles embed.FS

const hiveCookie = "__Host-eighti-hive"

type hiveSession struct {
	token string
	until time.Time
}
type hiveSessions struct {
	sync.Mutex
	values map[string]hiveSession
}

func (s *hiveSessions) start(w http.ResponseWriter, r *http.Request, token string) {
	var b [32]byte
	rand.Read(b[:])
	id := base64.RawURLEncoding.EncodeToString(b[:])
	s.Lock()
	defer s.Unlock()
	for k, v := range s.values {
		if time.Now().After(v.until) {
			delete(s.values, k)
		}
	}
	if c, e := r.Cookie(hiveCookie); e == nil {
		delete(s.values, c.Value)
	}
	if len(s.values) >= 2048 {
		http.Error(w, "session capacity", 503)
		return
	}
	s.values[id] = hiveSession{token, time.Now().Add(45 * time.Minute)}
	http.SetCookie(w, &http.Cookie{Name: hiveCookie, Value: id, Path: "/", HttpOnly: true, Secure: true, SameSite: http.SameSiteLaxMode, MaxAge: 2700})
	http.Redirect(w, r, "/hive/", http.StatusSeeOther)
}

func (s *hiveSessions) api(w http.ResponseWriter, r *http.Request, next http.Handler, origin string) {
	w.Header().Set("Cache-Control", "private, no-store")
	if "https://"+r.Host != origin || r.Header.Get("X-8i-Hive") != "1" || (r.Method == "POST" && r.Header.Get("Origin") != origin) {
		http.Error(w, "forbidden", 403)
		return
	}
	routes := map[string]string{"GET /hive/api/directory": "/v1/agents", "GET /hive/api/catalog": "/v1/catalog", "GET /hive/api/context": "/v1/hive/context", "POST /hive/api/send": "/v1/inbox/send", "POST /hive/api/logout": "logout", "POST /hive/api/select-re8ch": "select-re8ch"}
	path, ok := routes[r.Method+" "+r.URL.Path]
	if !ok || r.URL.RawQuery != "" {
		http.NotFound(w, r)
		return
	}
	cookies := r.CookiesNamed(hiveCookie)
	if len(cookies) != 1 {
		http.Error(w, "login required", 401)
		return
	}
	id := cookies[0].Value
	s.Lock()
	session, ok := s.values[id]
	if path == "logout" || time.Now().After(session.until) {
		delete(s.values, id)
	}
	s.Unlock()
	if path == "logout" {
		http.SetCookie(w, &http.Cookie{Name: hiveCookie, Path: "/", Secure: true, HttpOnly: true, MaxAge: -1})
		w.WriteHeader(204)
		return
	}
	if !ok || time.Now().After(session.until) {
		http.Error(w, "login required", 401)
		return
	}
	if path == "select-re8ch" {
		if origin != ownerOrigin {
			http.NotFound(w, r)
			return
		}
		selectReq, err := http.NewRequestWithContext(r.Context(), "POST", "https://db-rw.re8ch.com/identity/rest/v1/rpc/select_active_organization", strings.NewReader(`{"p_tenant_ref":"re8ch"}`))
		if err != nil {
			http.Error(w, "selection unavailable", 503)
			return
		}
		selectReq.Header.Set("Authorization", "Bearer "+session.token)
		selectReq.Header.Set("Content-Type", "application/json")
		client := http.Client{Timeout: 12 * time.Second, CheckRedirect: func(*http.Request, []*http.Request) error { return http.ErrUseLastResponse }}
		res, err := client.Do(selectReq)
		if err != nil {
			http.Error(w, "identity unavailable", 502)
			return
		}
		defer res.Body.Close()
		if res.StatusCode < 200 || res.StatusCode >= 300 {
			http.Error(w, "selection unavailable", 403)
			return
		}
		w.WriteHeader(http.StatusNoContent)
		return
	}
	req, err := http.NewRequestWithContext(r.Context(), r.Method, path, http.MaxBytesReader(w, r.Body, 65536))
	if err != nil {
		http.Error(w, "invalid request", 400)
		return
	}
	req.Header.Set("Authorization", "Bearer "+session.token)
	req.Header.Set("Content-Type", "application/json")
	next.ServeHTTP(w, req)
}

func hiveAssets(w http.ResponseWriter, r *http.Request) {
	if r.Method != "GET" && r.Method != "HEAD" {
		http.Error(w, "GET required", 405)
		return
	}
	name := strings.TrimPrefix(r.URL.Path, "/hive/")
	if r.URL.Path == "/" || name == "" {
		name = "index.html"
	}
	types := map[string]string{"index.html": "text/html; charset=utf-8", "app.js": "text/javascript; charset=utf-8", "style.css": "text/css; charset=utf-8", "portraits.json": "application/json"}
	typ, ok := types[name]
	if !ok {
		http.NotFound(w, r)
		return
	}
	b, err := hiveFiles.ReadFile("hive/" + name)
	if err != nil {
		http.NotFound(w, r)
		return
	}
	w.Header().Set("Content-Type", typ)
	w.Header().Set("Cache-Control", "no-store")
	w.Header().Set("X-Content-Type-Options", "nosniff")
	w.Header().Set("Referrer-Policy", "no-referrer")
	w.Header().Set("Content-Security-Policy", "default-src 'self'; img-src 'self' data:; object-src 'none'; frame-ancestors 'none'; base-uri 'none'; form-action 'none'")
	w.Write(b)
}
