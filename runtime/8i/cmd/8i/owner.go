package main

import (
	"bytes"
	"context"
	"crypto/rand"
	"crypto/sha256"
	"encoding/base64"
	"encoding/hex"
	"encoding/json"
	"html/template"
	"io"
	"net/http"
	"net/url"
	"regexp"
	"strings"
	"sync"
	"time"

	eighti "github.com/8iops/agent-gitops/runtime/8i"
)

const ownerCookie = "__Host-eighti-owner"
const ownerOrigin = "https://eighti.service.re8ch.com"
const ownerIssuer = "https://db-rw.re8ch.com/auth/v1"
const ownerGrant = "https://db-rw.re8ch.com/identity/rest/v1/rpc/tenant_agent_authorize"
const ownerRPC = "https://db-rw.re8ch.com/identity/rest/v1/rpc/identity_center"
const ownerBootstrap = "https://api.re8ch.com/auth/v2/agent-session/independent-bootstrap"

type ownerTarget struct {
	User    string `json:"userId"`
	Runtime string `json:"runtimeUID"`
	Sandbox string `json:"providerSandboxId"`
	Email   string `json:"expectedEmail"`
	Tenant  string `json:"organizationRef"`
	Managed bool   `json:"agentManaged"`
	Method  string `json:"loginMethod"`
	Apply   bool   `json:"apply"`
	Hash    string `json:"planHash,omitempty"`
	Key     string `json:"idempotencyKey"`
}
type ownerStep struct {
	Subject, Nonce, Stage, Verifier string
	Target                          ownerTarget
	Expires                         time.Time
}
type ownerFlow struct {
	auth     eighti.Authenticator
	clientID string
	mu       sync.Mutex
	steps    map[string]ownerStep
}

var ownerUUID = regexp.MustCompile(`^[a-f0-9]{8}-[a-f0-9]{4}-[a-f0-9]{4}-[a-f0-9]{4}-[a-f0-9]{12}$`)
var ownerSandbox = regexp.MustCompile(`^[a-f0-9]{32}$`)
var ownerEmail = regexp.MustCompile(`^[a-z][a-z0-9-]{0,62}@re8ch[.]com$`)
var planDigest = regexp.MustCompile(`^[a-f0-9]{64}$`)

func randomValue() string {
	var b [32]byte
	rand.Read(b[:])
	return base64.RawURLEncoding.EncodeToString(b[:])
}

// A single-use entry holds the exact target across redirects. Restart or expiry
// invalidates the form. No bearer, refresh token or code is kept here.
func (f *ownerFlow) put(w http.ResponseWriter, s ownerStep) bool {
	key := randomValue()
	f.mu.Lock()
	defer f.mu.Unlock()
	if len(f.steps) >= 512 {
		http.Error(w, "try later", 503)
		return false
	}
	f.steps[key] = s
	time.AfterFunc(time.Until(s.Expires), func() { f.mu.Lock(); delete(f.steps, key); f.mu.Unlock() })
	http.SetCookie(w, &http.Cookie{Name: ownerCookie, Value: key, Path: "/", HttpOnly: true, Secure: true, SameSite: http.SameSiteLaxMode, MaxAge: 300})
	return true
}
func (f *ownerFlow) take(r *http.Request, nonce string) (ownerStep, bool) {
	cookies := r.CookiesNamed(ownerCookie)
	if len(cookies) != 1 {
		return ownerStep{}, false
	}
	f.mu.Lock()
	defer f.mu.Unlock()
	key := cookies[0].Value
	s, ok := f.steps[key]
	if !ok || nonce == "" || s.Nonce != nonce || !time.Now().Before(s.Expires) {
		return ownerStep{}, false
	}
	delete(f.steps, key)
	return s, true
}
func ownerEntry(next http.Handler, auth eighti.Authenticator, issuer, clientID, origin string) http.Handler {
	if issuer != ownerIssuer || origin != ownerOrigin || !ownerUUID.MatchString(clientID) {
		return next
	}
	f := &ownerFlow{auth: auth, clientID: clientID, steps: make(map[string]ownerStep)}
	return http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		if r.URL.Path != "/owner" && !(r.URL.Path == "/login/callback" && strings.HasPrefix(r.URL.Query().Get("state"), "owner.")) {
			next.ServeHTTP(w, r)
			return
		}
		w.Header().Set("Cache-Control", "no-store")
		w.Header().Set("Content-Security-Policy", "default-src 'none'; base-uri 'none'; frame-ancestors 'none'; form-action 'self' https://db-rw.re8ch.com https://auth.re8ch.com")
		w.Header().Set("Referrer-Policy", "origin")
		w.Header().Set("X-Content-Type-Options", "nosniff")
		if !strings.EqualFold(r.Host, "eighti.service.re8ch.com") {
			http.Error(w, "invalid host", 400)
			return
		}
		if r.URL.Path == "/login/callback" {
			f.callback(w, r)
			return
		}
		if r.URL.RawQuery != "" {
			http.Error(w, "invalid request", 400)
			return
		}
		if r.Method == "GET" {
			f.start(w, r, ownerStep{Stage: "identify", Expires: time.Now().Add(5 * time.Minute)})
			return
		}
		if r.Method != "POST" || r.Header.Get("Origin") != ownerOrigin || r.Header.Get("Content-Type") != "application/x-www-form-urlencoded" {
			http.Error(w, "invalid request", 403)
			return
		}
		r.Body = http.MaxBytesReader(w, r.Body, 2048)
		if r.ParseForm() != nil {
			http.Error(w, "invalid request", 400)
			return
		}
		for _, v := range r.PostForm {
			if len(v) != 1 {
				http.Error(w, "invalid request", 400)
				return
			}
		}
		s, ok := f.take(r, r.PostForm.Get("nonce"))
		if !ok || s.Stage != r.PostForm.Get("action") {
			http.Error(w, "expired request", 403)
			return
		}
		switch s.Stage {
		case "plan":
			t := ownerTarget{User: r.PostForm.Get("user"), Runtime: r.PostForm.Get("runtime"), Email: r.PostForm.Get("email"), Sandbox: r.PostForm.Get("sandbox"), Tenant: "re8ch", Managed: true, Method: "one-time-link"}
			if len(r.PostForm) != 6 || !ownerUUID.MatchString(t.User) || t.User == s.Subject || !ownerUUID.MatchString(t.Runtime) || !ownerEmail.MatchString(t.Email) || !ownerSandbox.MatchString(t.Sandbox) {
				http.Error(w, "invalid target", 400)
				return
			}
			raw, _ := json.Marshal(t)
			hash := sha256.Sum256(append([]byte("8i-owner-v1:"+s.Subject+":"), raw...))
			t.Key = hex.EncodeToString(hash[:])
			s.Target = t
		case "apply", "grant":
			if len(r.PostForm) != 2 || !planDigest.MatchString(s.Target.Hash) {
				http.Error(w, "invalid confirmation", 403)
				return
			}
			s.Target.Apply = true
		default:
			http.Error(w, "invalid action", 403)
			return
		}
		f.start(w, r, s)
	})
}
func (f *ownerFlow) start(w http.ResponseWriter, r *http.Request, s ownerStep) {
	s.Nonce = "owner." + randomValue()
	s.Verifier = randomValue()
	challenge := sha256.Sum256([]byte(s.Verifier))
	if !f.put(w, s) {
		return
	}
	params := url.Values{"client_id": {f.clientID}, "redirect_uri": {ownerOrigin + "/login/callback"}, "response_type": {"code"}, "scope": {"openid profile"}, "state": {s.Nonce}, "code_challenge_method": {"S256"}, "code_challenge": {base64.RawURLEncoding.EncodeToString(challenge[:])}}
	http.Redirect(w, r, ownerIssuer+"/oauth/authorize?"+params.Encode(), 303)
}

func ownerRequest(ctx context.Context, endpoint, bearer string, input, output any) bool {
	raw, err := json.Marshal(input)
	if err != nil {
		return false
	}
	req, err := http.NewRequestWithContext(ctx, "POST", endpoint, bytes.NewReader(raw))
	if err != nil {
		return false
	}
	req.Header.Set("Authorization", "Bearer "+bearer)
	req.Header.Set("Content-Type", "application/json")
	c := http.Client{CheckRedirect: func(*http.Request, []*http.Request) error { return http.ErrUseLastResponse }}
	res, err := c.Do(req)
	if err != nil {
		return false
	}
	defer res.Body.Close()
	data, err := io.ReadAll(io.LimitReader(res.Body, 65537))
	return err == nil && len(data) <= 65536 && res.StatusCode == 200 && json.Unmarshal(data, output) == nil
}
func (f *ownerFlow) callback(w http.ResponseWriter, r *http.Request) {
	q, err := url.ParseQuery(r.URL.RawQuery)
	if err != nil || r.Method != "GET" || q.Has("error") || len(q["state"]) != 1 || len(q["code"]) != 1 || q.Get("code") == "" || len(q.Get("code")) > 2048 {
		http.Error(w, "invalid callback", 400)
		return
	}
	s, ok := f.take(r, q.Get("state"))
	if !ok || s.Verifier == "" {
		http.Error(w, "expired authorization", 403)
		return
	}
	http.SetCookie(w, &http.Cookie{Name: ownerCookie, Path: "/", HttpOnly: true, Secure: true, SameSite: http.SameSiteLaxMode, MaxAge: -1})
	ctx, cancel := context.WithTimeout(r.Context(), 70*time.Second)
	defer cancel()
	token := exchangeCode(ctx, w, ownerIssuer, f.clientID, ownerOrigin+"/login/callback", q.Get("code"), s.Verifier)
	if token == "" {
		return
	}
	s.Verifier = ""
	actor, err := f.auth.Authenticate(ctx, token)
	if err != nil || actor.Role != "admin" || actor.Organization != "admin" || !ownerUUID.MatchString(actor.Subject) || (s.Subject != "" && actor.Subject != s.Subject) || actor.Subject == s.Target.User {
		http.Error(w, "active administrator required", 403)
		return
	}
	var identity struct {
		PlatformAdmin bool
		Organizations []struct{ TenantRef, Kind, Role string }
	}
	if !ownerRequest(ctx, ownerRPC, token, struct{}{}, &identity) || !identity.PlatformAdmin {
		http.Error(w, "owner verification failed", 403)
		return
	}
	owners := 0
	for _, org := range identity.Organizations {
		if org.TenantRef == "admin" && org.Kind == "system" && org.Role == "owner" {
			owners++
		}
	}
	if owners != 1 || !time.Now().Before(s.Expires) {
		http.Error(w, "current platform owner required", 403)
		return
	}
	s.Subject = actor.Subject
	if s.Stage == "identify" {
		s.Stage = "plan"
	} else if s.Stage == "grant" {
		t := s.Target
		until := time.Now().UTC().Add(7 * 24 * time.Hour).Truncate(time.Second)
		var grant struct {
			AuthorizationID, UserID, RuntimeUID, ProviderSandboxID, OrganizationRef, Purpose string
			StandingGrantUntil, ExpiresAt                                                    time.Time
		}
		if !t.Apply || !ownerRequest(ctx, ownerGrant, token, map[string]any{"p_subject": t.User, "p_runtime": t.Runtime, "p_sandbox": t.Sandbox, "p_tenant": t.Tenant, "p_until": until}, &grant) ||
			!ownerUUID.MatchString(grant.AuthorizationID) || grant.UserID != t.User || grant.RuntimeUID != t.Runtime || grant.ProviderSandboxID != t.Sandbox || grant.OrganizationRef != "re8ch" || grant.Purpose != "tenant-agent" || !grant.ExpiresAt.After(time.Now()) || grant.ExpiresAt.After(grant.StandingGrantUntil) || grant.StandingGrantUntil.After(until) {
			http.Error(w, "租户授权未确认，请先核查回执。", 502)
			return
		}
		w.Header().Set("Content-Type", "text/plain; charset=utf-8")
		io.WriteString(w, "租户授权已确认。请在目标客机核实实际访问。")
		return
	} else {
		var receipt struct {
			State, PlanHash string
			ExpiresAt       time.Time
		}
		if !ownerRequest(ctx, ownerBootstrap, token, s.Target, &receipt) || !planDigest.MatchString(receipt.PlanHash) || !receipt.ExpiresAt.After(time.Now()) {
			http.Error(w, "操作结果未确认，请先核查回执。", 502)
			return
		}
		if s.Target.Apply {
			if receipt.State != "sealed" || receipt.PlanHash != s.Target.Hash {
				http.Error(w, "unexpected receipt", 502)
				return
			}
			s.Stage = "grant"
			s.Target.Email = ""
		} else {
			if receipt.State != "planned" {
				http.Error(w, "unexpected plan", 502)
				return
			}
			s.Target.Hash = receipt.PlanHash
			s.Stage = "apply"
		}
		if receipt.ExpiresAt.Before(s.Expires) {
			s.Expires = receipt.ExpiresAt
		}
	}
	s.Nonce = randomValue()
	if !f.put(w, s) {
		return
	}
	w.Header().Set("Content-Type", "text/html; charset=utf-8")
	_ = ownerForm.Execute(w, struct{ Stage, Nonce, Ref string }{s.Stage, s.Nonce, strings.TrimSuffix(s.Target.Email, "@re8ch.com")})
}

var ownerForm = template.Must(template.New("owner").Parse(`<!doctype html><html lang="zh-CN"><meta charset="utf-8"><title>8i · Agent 登录授权</title>
<main><h1>Agent 登录授权</h1><p>仅限 re8ch 组织的单个受管 Agent，使用一次性登录链接。每次操作需重新验证平台所有者。</p>
<form method="post" action="/owner" autocomplete="off">
<input type="hidden" name="nonce" value="{{.Nonce}}"><input type="hidden" name="action" value="{{.Stage}}">
{{if eq .Stage "plan"}}
<p><label>Agent 用户 UUID <input required name="user"></label></p>
<p><label>已核实邮箱 <input required type="email" name="email"></label></p>
<p><label>运行实例 UID <input required name="runtime"></label></p>
<p><label>Cube Sandbox ID <input required name="sandbox"></label></p>
<button>授权生成计划，不执行登录</button>
{{else if eq .Stage "grant"}}
<p>登录会话已封存。可为同一 Agent 授予最长七天的 re8ch 租户访问权。实际会话仍受有效期约束。</p>
<button>单独确认租户授权</button>
{{else}}
<p>目标 {{.Ref}} 已完成预演。确认后将申请并交付该 Agent 的登录会话。</p>
<button>确认交付本次计划</button>
{{end}}</form><p><a href="/">返回目录</a></p></main></html>`))
