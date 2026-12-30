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

	eighti "github.com/8iops/agent-gitops/runtime/8i"
	"golang.org/x/oauth2"
)

const (
	loginCookie   = "__Host-merchant-pkce"
	sessionCookie = "__Host-merchant-web"
	loginRedirect = "/login/callback"
)

var nonce = regexp.MustCompile("^[a-zA-Z0-9_-]{43}$")

var signInURL = regexp.MustCompile(`^https://auth[.]re8ch[.]com/[?]authorization_id=[A-Za-z0-9_-]{1,256}$`)

type session struct {
	tokens oauth2.TokenSource
	until  time.Time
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
	who, err := p.auth.Authenticate(eighti.WithMerchantWorkspace(ctx), token)
	return err == nil && who.Subject == p.subject && who.Organization == "re8ch" && who.Role == "admin"
}
func (p *portal) login(w http.ResponseWriter, r *http.Request) {
	verifier, state := randomID(), randomID()
	challenge := sha256.Sum256([]byte(verifier))
	q := url.Values{"client_id": {p.clientID}, "redirect_uri": {p.origin + loginRedirect}, "response_type": {"code"}, "scope": {"openid profile offline_access"}, "state": {state}, "code_challenge_method": {"S256"}, "code_challenge": {base64.RawURLEncoding.EncodeToString(challenge[:])}}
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
		Access    string `json:"access_token"`
		Refresh   string `json:"refresh_token"`
		ExpiresIn int64  `json:"expires_in"`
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
	s, lifetime := p.webSession(v.Access, v.Refresh, v.ExpiresIn)
	p.sessions[id] = s
	http.SetCookie(w, cookie(sessionCookie, id, int(lifetime/time.Second)))
	http.Redirect(w, r, "/", 303)
}
func (p *portal) live(id string) bool {
	p.mu.Lock()
	defer p.mu.Unlock()
	return time.Now().Before(p.sessions[id].until)
}

// A single rotating token source serves all tabs and desktop watchers for this login.
// It must outlive the callback request. The identity HTTP client bounds each exchange.
func (p *portal) webSession(access, refresh string, seconds int64) (session, time.Duration) {
	const maximum = 7 * 24 * time.Hour
	now := time.Now()
	t := &oauth2.Token{AccessToken: access}
	if refresh == "" || seconds <= 0 {
		ttl := 30 * time.Minute
		if seconds > 0 && seconds < int64(ttl/time.Second) {
			ttl = time.Duration(seconds) * time.Second
		}
		return session{oauth2.StaticTokenSource(t), now.Add(ttl)}, ttl
	}
	t.RefreshToken = refresh
	t.Expiry = now.Add(time.Duration(min(seconds, int64(maximum/time.Second))) * time.Second)
	cfg := oauth2.Config{ClientID: p.clientID, Endpoint: oauth2.Endpoint{
		TokenURL:  issuer + "/oauth/token?grant_type=refresh_token",
		AuthStyle: oauth2.AuthStyleInParams,
	}}
	ctx := context.WithValue(context.Background(), oauth2.HTTPClient, p.identity)
	tokens := oauth2.ReuseTokenSourceWithExpiry(t, cfg.TokenSource(ctx, t), min(time.Minute, t.Expiry.Sub(now)/4))
	return session{tokens, now.Add(maximum)}, maximum
}

func (p *portal) trustedSession(ctx context.Context, id string, s session) bool {
	if ctx.Err() != nil || s.tokens == nil || !p.live(id) {
		return false
	}
	t, err := s.tokens.Token()
	if err != nil {
		if result, ok := err.(*oauth2.RetrieveError); ok && result.ErrorCode == "invalid_grant" {
			p.mu.Lock()
			delete(p.sessions, id)
			p.mu.Unlock()
		}
		return false
	}
	return p.trusted(ctx, t.AccessToken) && ctx.Err() == nil && p.live(id)
}
