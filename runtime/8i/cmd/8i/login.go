package main

import (
	"context"
	"crypto/rand"
	"crypto/sha256"
	"encoding/base64"
	"encoding/json"
	"html/template"
	"io"
	"net/http"
	"net/url"
	"regexp"
	"strings"
	"time"
)

const loginCookie = "__Host-eighti-pkce"

var loginValue = regexp.MustCompile(`^[A-Za-z0-9_-]{43}$`)
var loginPage = template.Must(template.New("login").Parse(`<!doctype html><html lang="zh-CN"><meta charset="utf-8"><meta name="viewport" content="width=device-width"><title>8i · Live Directory</title>
<main><h1>8i · Live Directory</h1>
{{if .Enabled}}<a href="/login/start">通过 User Hub 登录并读取当前组织目录</a> · <a href="/login/catalog">登录并读取工具目录</a><p>本次读取完成后，8i 不保存登录令牌。</p>
{{else}}<p>尚未配置获批的 User Hub 登录客户端。目录 API 仍接受有效的身份令牌。</p>{{end}}
{{if .Owner}}<p><a href="/owner">平台所有者 · 单独授权 Agent 登录</a></p>{{end}}
<p><a href="{{.Discovery}}">身份服务配置</a> · <a href="/docs/">API 文档</a> · <a href="/api/openapi.json">OpenAPI</a></p></main></html>`))

// This adapter is specific to User Hub. Never derive a callback from proxy headers.
func loginHandler(next http.Handler, issuer, clientID, origin string) http.Handler {
	u, err := url.Parse(origin)
	enabled := err == nil && u.Scheme == "https" && u.Hostname() != "" && u.User == nil && origin == "https://"+u.Host &&
		regexp.MustCompile(`^[A-Za-z0-9_-]{1,128}$`).MatchString(clientID) && strings.HasSuffix(issuer, "/auth/v1")
	redirect := origin + "/login/callback"
	sessions := &hiveSessions{values: make(map[string]hiveSession)}
	return http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		if r.URL.Path == "/login/hive/" {
			http.Redirect(w, r, "/login/hive", http.StatusSeeOther)
			return
		}
		if r.URL.Path == "/login/hive" && r.Method == "GET" && !r.URL.Query().Has("fresh") {
			if c, e := r.Cookie(hiveCookie); e == nil {
				sessions.Lock()
				session, ok := sessions.values[c.Value]
				sessions.Unlock()
				if ok && time.Now().Before(session.until) {
					http.Redirect(w, r, "/hive/", http.StatusSeeOther)
					return
				}
			}
		}
		if r.URL.Path == "/.well-known/re8ch-workspaces.json" {
			w.Header().Set("Content-Type", "application/json")
			b, _ := hiveFiles.ReadFile("hive/workspaces.json")
			w.Write(b)
			return
		}
		if r.URL.Path == "/hive" {
			http.Redirect(w, r, "/hive/", 302)
			return
		}
		if strings.HasPrefix(r.URL.Path, "/hive/api/") {
			sessions.api(w, r, next, origin)
			return
		}
		if strings.HasPrefix(r.URL.Path, "/hive/") || (r.URL.Path == "/" && enabled) {
			hiveAssets(w, r)
			return
		}
		switch r.URL.Path {
		case "/", "/login", "/login/start", "/login/catalog", "/login/hive", "/login/callback":
		default:
			next.ServeHTTP(w, r)
			return
		}
		w.Header().Set("Cache-Control", "no-store")
		w.Header().Set("Referrer-Policy", "no-referrer")
		w.Header().Set("Content-Security-Policy", "default-src 'none'; frame-ancestors 'none'; base-uri 'none'")
		if r.Method != http.MethodGet {
			http.Error(w, "GET required", 405)
			return
		}
		if r.URL.Path == "/" || r.URL.Path == "/login" {
			w.Header().Set("Content-Type", "text/html; charset=utf-8")
			_ = loginPage.Execute(w, struct {
				Enabled, Owner bool
				Discovery      string
			}{enabled, issuer == ownerIssuer && origin == ownerOrigin && ownerUUID.MatchString(clientID), issuer + "/.well-known/openid-configuration"})
			return
		}
		if !enabled || !strings.EqualFold(r.Host, u.Host) {
			http.Error(w, "login unavailable", 503)
			return
		}
		cookie := &http.Cookie{Name: loginCookie, Path: "/", Secure: true, HttpOnly: true, SameSite: http.SameSiteLaxMode, MaxAge: 300}
		if r.URL.Path == "/login/start" || r.URL.Path == "/login/catalog" || r.URL.Path == "/login/hive" {
			var seed [64]byte
			rand.Read(seed[:])
			state := base64.RawURLEncoding.EncodeToString(seed[:32])
			verifier := base64.RawURLEncoding.EncodeToString(seed[32:])
			challenge := sha256.Sum256([]byte(verifier))
			if r.URL.Path == "/login/catalog" {
				state = "catalog_" + state
			}
			if r.URL.Path == "/login/hive" {
				state = "hive_" + state
			}
			cookie.Value = state + "." + verifier
			http.SetCookie(w, cookie)
			params := url.Values{"client_id": {clientID}, "redirect_uri": {redirect}, "response_type": {"code"}, "scope": {"openid profile"}, "state": {state}, "code_challenge_method": {"S256"}, "code_challenge": {base64.RawURLEncoding.EncodeToString(challenge[:])}}
			http.Redirect(w, r, issuer+"/oauth/authorize?"+params.Encode(), http.StatusFound)
			return
		}
		cookie.MaxAge = -1
		http.SetCookie(w, cookie)
		cookies := r.CookiesNamed(loginCookie)
		q, err := url.ParseQuery(r.URL.RawQuery)
		if err != nil || len(cookies) != 1 || len(q["state"]) != 1 || len(q["code"]) != 1 || q.Has("error") || q.Get("code") == "" || len(q.Get("code")) > 2048 {
			http.Error(w, "invalid login callback", 400)
			return
		}
		state, verifier, _ := strings.Cut(cookies[0].Value, ".")
		path := "/v1/agents"
		nonce := state
		if len(state) > 43 && strings.HasPrefix(state, "catalog_") {
			nonce = strings.TrimPrefix(state, "catalog_")
			path = "/v1/catalog"
		}
		hive := strings.HasPrefix(state, "hive_")
		if hive {
			nonce = strings.TrimPrefix(state, "hive_")
		}
		if !loginValue.MatchString(nonce) || !loginValue.MatchString(verifier) || q.Get("state") != state {
			http.Error(w, "invalid login state", 400)
			return
		}
		ctx, cancel := context.WithTimeout(r.Context(), 12*time.Second)
		defer cancel()
		access := exchangeCode(ctx, w, issuer, clientID, redirect, q.Get("code"), verifier)
		if access == "" {
			return
		}
		if hive {
			sessions.start(w, r, access)
			return
		}
		// Use the normal OIDC and active membership checks. No browser token or persistent session.
		read, _ := http.NewRequestWithContext(ctx, "GET", path, nil)
		read.Header.Set("Authorization", "Bearer "+access)
		next.ServeHTTP(w, read)
	})
}

func exchangeCode(ctx context.Context, w http.ResponseWriter, issuer, clientID, redirect, code, verifier string) string {
	form := url.Values{"grant_type": {"authorization_code"}, "client_id": {clientID}, "redirect_uri": {redirect}, "code": {code}, "code_verifier": {verifier}}
	req, err := http.NewRequestWithContext(ctx, "POST", issuer+"/oauth/token?grant_type=authorization_code", strings.NewReader(form.Encode()))
	if err != nil {
		http.Error(w, "login unavailable", 503)
		return ""
	}
	req.Header.Set("Content-Type", "application/x-www-form-urlencoded")
	client := http.Client{CheckRedirect: func(*http.Request, []*http.Request) error { return http.ErrUseLastResponse }}
	res, err := client.Do(req)
	if err != nil {
		http.Error(w, "identity unavailable", 502)
		return ""
	}
	defer res.Body.Close()
	var token struct {
		Access string `json:"access_token"`
	}
	if res.StatusCode != 200 || json.NewDecoder(io.LimitReader(res.Body, 65536)).Decode(&token) != nil || token.Access == "" || strings.ContainsAny(token.Access, " \r\n") {
		http.Error(w, "login failed", 401)
		return ""
	}
	return token.Access
}
