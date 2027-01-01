package main

import (
	"crypto/rand"
	"crypto/sha256"
	"embed"
	"encoding/base64"
	"encoding/hex"
	"fmt"
	"github.com/8iops/agent-gitops/runtime/8i"
	"net/http"
	"strings"
	"sync"
	"time"
)

//go:embed hive/*
var hiveFiles embed.FS

// hiveBuild names the page this binary serves, so an open tab can tell that it is old.
var hiveBuild = func() string {
	h := sha256.New()
	files, _ := hiveFiles.ReadDir("hive")
	for _, f := range files {
		b, _ := hiveFiles.ReadFile("hive/" + f.Name())
		fmt.Fprintf(h, "%s %d\n", f.Name(), len(b))
		h.Write(b)
	}
	return hex.EncodeToString(h.Sum(nil))[:16]
}()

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
	w.Header().Set("X-8i-Hive-Build", hiveBuild)
	// 8i.fyi signs people in itself and sends their token here. A browser never adds that
	// header by itself, so only the cookie session needs the origin check.
	bearer := r.Header.Get("Authorization")
	if "https://"+r.Host != origin || r.Header.Get("X-8i-Hive") != "1" || (bearer == "" && r.Method == "POST" && r.Header.Get("Origin") != origin) {
		http.Error(w, "forbidden", 403)
		return
	}
	routes := map[string]string{"POST /hive/api/devices": "/internal/hive/devices", "POST /hive/api/history": "/internal/hive/history", "GET /hive/api/directory": "/v1/agents", "GET /hive/api/catalog": "/v1/catalog", "GET /hive/api/context": "/v1/hive/context", "POST /hive/api/send": "/v1/inbox/send", "POST /hive/api/logout": "logout",
		"GET /hive/api/nodes": "/internal/hive/nodes", "POST /hive/api/node-pair": "/internal/hive/node-pair", "POST /hive/api/node-send": "/internal/hive/node-send",
		"POST /hive/api/node-cancel": "/internal/hive/node-cancel", "POST /hive/api/node-remove": "/internal/hive/node-remove"}
	path, ok := routes[r.Method+" "+r.URL.Path]
	if !ok || r.URL.RawQuery != "" {
		http.NotFound(w, r)
		return
	}
	if bearer != "" && path != "logout" {
		forwardHive(w, r, next, path, bearer)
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
	forwardHive(w, r, next, path, "Bearer "+session.token)
}

func forwardHive(w http.ResponseWriter, r *http.Request, next http.Handler, path, bearer string) {
	ctx := eighti.WithHiveWorkspace(r.Context(), r.Header.Get("X-8i-Workspace"))
	req, err := http.NewRequestWithContext(ctx, r.Method, path, http.MaxBytesReader(w, r.Body, 65536))
	if err != nil {
		http.Error(w, "invalid request", 400)
		return
	}
	req.Header.Set("Authorization", bearer)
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
	types := map[string]string{"index.html": "text/html; charset=utf-8", "app.js": "text/javascript; charset=utf-8", "reply.js": "text/javascript; charset=utf-8", "marks.js": "text/javascript; charset=utf-8", "theme.js": "text/javascript; charset=utf-8", "style.css": "text/css; charset=utf-8", "portraits.json": "application/json",
		"comb.js": "text/javascript; charset=utf-8", "three.module.min.js": "text/javascript; charset=utf-8", "three.core.min.js": "text/javascript; charset=utf-8", "UI-LICENSES": "text/plain; charset=utf-8", "THREE-LICENSE": "text/plain; charset=utf-8",
		"favicon.svg": "image/svg+xml", "apple-touch-icon.png": "image/png"}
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
	if strings.HasPrefix(name, "three.") {
		// 720 KB of vendored library; nothing in it is specific to a session.
		w.Header().Set("Cache-Control", "public, max-age=604800")
	}
	w.Header().Set("X-Content-Type-Options", "nosniff")
	w.Header().Set("Referrer-Policy", "no-referrer")
	w.Header().Set("Content-Security-Policy", "default-src 'self'; connect-src 'self' https://re8ch.com; script-src 'self' https://brand-assets.re8ch.com; style-src 'self' 'unsafe-inline' https://brand-assets.re8ch.com; img-src 'self' data: https://brand-assets.re8ch.com https://raw.githubusercontent.com/8iops/agent-gitops/page-pictures/; font-src 'self' https://brand-assets.re8ch.com; object-src 'none'; frame-ancestors 'none'; base-uri 'none'; form-action 'none'")
	w.Write(b)
}
