package main

import (
	"context"
	"crypto/rand"
	"crypto/sha256"
	"encoding/base64"
	"encoding/json"
	"io"
	"net/http"
	"net/url"
	"regexp"
	"strings"
	"time"
)

const (
	loginCookie   = "__Host-merchant-pkce"
	sessionCookie = "__Host-merchant-web"
	loginRedirect = "/login/callback"
)

var nonce = regexp.MustCompile("^[a-zA-Z0-9_-]{43}$")

var signInURL = regexp.MustCompile(`^https://auth[.]re8ch[.]com/[?]authorization_id=[A-Za-z0-9_-]{1,256}$`)

type session struct {
	token string
	until time.Time
}

func randomID() string {
	var b [32]byte
	rand.Read(b[:])
	return base64.RawURLEncoding.EncodeToString(b[:])
}
func cookie(name, value string, ttl int) *http.Cookie {
	return &http.Cookie{Name: name, Value: value, Path: "/", Secure: true, HttpOnly: true, SameSite: http.SameSiteLaxMode, MaxAge: ttl}
}
func (p *portal) trusted(ctx context.Context, token string) bool {
	if token == "" || len(token) > 16384 || strings.ContainsAny(token, " \t\r\n") {
		return false
	}
	ctx, cancel := context.WithTimeout(ctx, 6*time.Second)
	defer cancel()
	who, err := p.auth.Authenticate(ctx, token)
	return err == nil && who.Subject == p.subject && who.Organization == "re8ch" && who.Role == "admin"
}
func (p *portal) login(w http.ResponseWriter, r *http.Request) {
	verifier, state := randomID(), randomID()
	challenge := sha256.Sum256([]byte(verifier))
	q := url.Values{"client_id": {p.clientID}, "redirect_uri": {p.origin + loginRedirect}, "response_type": {"code"}, "scope": {"openid profile"}, "state": {state}, "code_challenge_method": {"S256"}, "code_challenge": {base64.RawURLEncoding.EncodeToString(challenge[:])}}
	req, err := http.NewRequestWithContext(r.Context(), http.MethodGet, issuer+"/oauth/authorize?"+q.Encode(), nil)
	if err != nil {
		w.WriteHeader(http.StatusInternalServerError)
		return
	}
	// Use a cookieless client and never follow the issuer's redirect.
	client := http.Client{Timeout: p.identity.Timeout, Transport: p.identity.Transport, CheckRedirect: noRedirect}
	resp, err := client.Do(req)
	if err != nil {
		w.WriteHeader(http.StatusBadGateway)
		return
	}
	defer resp.Body.Close()
	locations := resp.Header.Values("Location")
	if resp.StatusCode != http.StatusFound || len(locations) != 1 || !signInURL.MatchString(locations[0]) {
		w.WriteHeader(http.StatusBadGateway)
		return
	}
	http.SetCookie(w, cookie(loginCookie, state+"."+verifier, 300))
	w.Header().Set("Location", locations[0])
	w.WriteHeader(http.StatusFound)
}
func (p *portal) callback(w http.ResponseWriter, r *http.Request) {
	http.SetCookie(w, cookie(loginCookie, "", -1))
	cookies := r.CookiesNamed(loginCookie)
	q, err := url.ParseQuery(r.URL.RawQuery)
	if err != nil || len(cookies) != 1 || len(q["state"]) != 1 || len(q["code"]) != 1 || q.Has("error") || q.Get("code") == "" || len(q.Get("code")) > 2048 {
		w.WriteHeader(400)
		return
	}
	state, verifier, _ := strings.Cut(cookies[0].Value, ".")
	if !nonce.MatchString(state) || !nonce.MatchString(verifier) || state != q.Get("state") {
		w.WriteHeader(400)
		return
	}
	form := url.Values{"grant_type": {"authorization_code"}, "client_id": {p.clientID}, "redirect_uri": {p.origin + loginRedirect}, "code": {q.Get("code")}, "code_verifier": {verifier}}
	req, err := http.NewRequestWithContext(r.Context(), "POST", issuer+"/oauth/token?grant_type=authorization_code", strings.NewReader(form.Encode()))
	if err != nil {
		w.WriteHeader(500)
		return
	}
	req.Header.Set("Content-Type", "application/x-www-form-urlencoded")
	response, err := p.identity.Do(req)
	if err != nil {
		w.WriteHeader(502)
		return
	}
	defer response.Body.Close()
	var v struct {
		Access string `json:"access_token"`
	}
	if response.StatusCode != 200 || json.NewDecoder(io.LimitReader(response.Body, 65536)).Decode(&v) != nil || !p.trusted(r.Context(), v.Access) {
		w.WriteHeader(401)
		return
	}
	id := randomID()
	p.mu.Lock()
	defer p.mu.Unlock()
	for key, s := range p.sessions {
		if time.Now().After(s.until) {
			delete(p.sessions, key)
		}
	}
	for _, old := range r.CookiesNamed(sessionCookie) {
		delete(p.sessions, old.Value)
	}
	if len(p.sessions) >= 32 {
		w.WriteHeader(429)
		return
	}
	p.sessions[id] = session{v.Access, time.Now().Add(30 * time.Minute)}
	http.SetCookie(w, cookie(sessionCookie, id, 1800))
	http.Redirect(w, r, "/", 303)
}
func (p *portal) live(id string) bool {
	p.mu.Lock()
	defer p.mu.Unlock()
	return time.Now().Before(p.sessions[id].until)
}
