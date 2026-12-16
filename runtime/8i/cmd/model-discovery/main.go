// Private supplier endpoint for one reviewed, read-only Catalog operation.
package main

import (
	"crypto/rsa"
	"encoding/json"
	"github.com/go-jose/go-jose/v4"
	"github.com/go-jose/go-jose/v4/jwt"
	"io"
	"net/http"
	"net/url"
	"os"
	"strings"
	"time"
)

type grant struct {
	Subject, VirtualKey string
	Models              []string
	Until               time.Time
}
type policy struct {
	Issuer, Audience, Tenant, Owner, Binding, Gateway string
	SigningKey                                        jose.JSONWebKey
	Callers                                           []grant
}
type invocation struct {
	jwt.Claims
	Tenant  string   `json:"active_org_ref"`
	Owner   string   `json:"owner_org_ref"`
	Tool    string   `json:"tool_ref"`
	Binding string   `json:"binding_ref"`
	Scopes  []string `json:"scopes"`
}

func origin(raw string) bool {
	u, err := url.Parse(raw)
	return err == nil && u.Scheme == "https" && u.Hostname() != "" && raw == "https://"+u.Host && u.User == nil
}

func (p policy) resolve(raw string, now time.Time) (grant, bool) {
	key, ok := p.SigningKey.Key.(*rsa.PublicKey)
	if !ok || key.N.BitLen() < 2048 || p.SigningKey.KeyID == "" || !origin(p.Audience) || !origin(p.Gateway) || strings.EqualFold(p.Audience, p.Gateway) || p.Issuer == "" || p.Tenant == "" || p.Owner == "" || p.Binding == "" {
		return grant{}, false
	}
	tok, err := jwt.ParseSigned(raw, []jose.SignatureAlgorithm{jose.RS256})
	if err != nil || len(tok.Headers) != 1 || tok.Headers[0].KeyID != p.SigningKey.KeyID {
		return grant{}, false
	}
	var v invocation
	if tok.Claims(key, &v) != nil || v.ValidateWithLeeway(jwt.Expected{Issuer: p.Issuer, Time: now}, 0) != nil ||
		len(v.Audience) != 1 || v.Audience[0] != p.Audience || v.Subject == "" || v.ID == "" || v.Expiry == nil || !v.Expiry.Time().After(now) || v.Expiry.Time().After(now.Add(300*time.Second)) ||
		v.Tenant != p.Tenant || v.Owner != p.Owner || v.Binding != p.Binding || v.Tool != "tool://litellm/models" ||
		len(v.Scopes) != 1 || v.Scopes[0] != "litellm.models.read" {
		return grant{}, false
	}
	var found grant
	for _, g := range p.Callers {
		if g.Subject == v.Subject {
			if found.Subject != "" || !now.Before(g.Until) || len(g.Models) == 0 || !strings.HasPrefix(g.VirtualKey, "sk-") || len(g.VirtualKey) < 20 || strings.ContainsAny(g.VirtualKey, " \n\t\r") {
				return grant{}, false
			}
			found = g
		}
	}
	for _, g := range p.Callers {
		if g.Subject != v.Subject && g.VirtualKey == found.VirtualKey {
			return grant{}, false
		}
	}
	if v.Expiry.Time().Before(found.Until) {
		found.Until = v.Expiry.Time()
	}
	return found, found.Subject != ""
}

type model struct {
	ID string `json:"id"`
}
type endpoint struct {
	file   string
	client *http.Client
}

func (e endpoint) ServeHTTP(w http.ResponseWriter, r *http.Request) {
	w.Header().Set("Cache-Control", "no-store")
	if r.Method != "GET" || r.URL.RequestURI() != "/v1/models" || r.ContentLength != 0 || len(r.Header.Values("Authorization")) != 1 {
		w.WriteHeader(400)
		return
	}
	raw, ok := strings.CutPrefix(r.Header.Get("Authorization"), "Bearer ")
	if !ok || len(raw) > 16384 {
		w.WriteHeader(401)
		return
	}
	f, err := os.Open(e.file)
	if err != nil {
		w.WriteHeader(503)
		return
	}
	defer f.Close()
	st, err := f.Stat()
	var p policy
	if err != nil || !st.Mode().IsRegular() || st.Mode().Perm()&0077 != 0 || st.Size() > 1<<20 {
		w.WriteHeader(503)
		return
	}
	data, err := io.ReadAll(io.LimitReader(f, 1<<20))
	if err != nil || json.Unmarshal(data, &p) != nil {
		w.WriteHeader(503)
		return
	}
	g, ok := p.resolve(raw, time.Now())
	if !ok {
		w.WriteHeader(403)
		return
	}
	req, err := http.NewRequestWithContext(r.Context(), "GET", p.Gateway+"/v1/models", nil)
	if err != nil {
		w.WriteHeader(503)
		return
	}
	req.Header.Set("x-litellm-api-key", g.VirtualKey)
	resp, err := e.client.Do(req)
	if err != nil {
		w.WriteHeader(502)
		return
	}
	defer resp.Body.Close()
	var result struct {
		Data []model `json:"data"`
	}
	body, err := io.ReadAll(io.LimitReader(resp.Body, 1<<20+1))
	if resp.StatusCode != 200 || err != nil || len(body) > 1<<20 || json.Unmarshal(body, &result) != nil || result.Data == nil {
		w.WriteHeader(502)
		return
	}
	// Expose only model IDs common to the grant and the live virtual key.
	visible := make([]model, 0)
	for _, m := range result.Data {
		for _, id := range g.Models {
			if id == m.ID && id != "" && id != g.VirtualKey && id != raw {
				visible = append(visible, m)
				break
			}
		}
	}
	if !g.Until.After(time.Now()) {
		w.WriteHeader(403)
		return
	}
	w.Header().Set("Content-Type", "application/json")
	_ = json.NewEncoder(w).Encode(map[string]any{"object": "list", "data": visible})
}

func main() {
	c := &http.Client{Timeout: 8 * time.Second, Transport: &http.Transport{}, CheckRedirect: func(*http.Request, []*http.Request) error { return http.ErrUseLastResponse }}
	s := http.Server{Addr: "127.0.0.1:8789", Handler: endpoint{"/run/8i-model-discovery/grants.json", c}, ReadTimeout: 5 * time.Second, WriteTimeout: 12 * time.Second, IdleTimeout: 15 * time.Second}
	if s.ListenAndServe() != nil {
		os.Exit(1)
	}
}
