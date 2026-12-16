package eighti

import (
	"context"
	"crypto/sha256"
	"encoding/base64"
	"encoding/json"
	"errors"
	"fmt"
	"io"
	"net/http"
	"net/url"
	"strings"
	"time"
)

type InstallationAuthority struct {
	Endpoint     string `json:"endpoint"`
	Issuer       string `json:"issuer"`
	Organization string `json:"organization"`
	Installation string `json:"installation"`
}

type installationAuth struct {
	InstallationAuthority
	user   Authenticator
	client *http.Client
}

func (r *Runtime) ConfigureInstallation(a InstallationAuthority) error {
	u, e := url.Parse(a.Endpoint)
	if e != nil || u.Scheme != "https" || u.Hostname() == "" || u.User != nil || u.RequestURI() != "/internal/v1/installation/identity" || u.Fragment != "" || !strings.HasPrefix(a.Issuer, "https://") || !tenantName.MatchString(a.Organization) || !tenantName.MatchString(a.Installation) {
		return errors.New("invalid installation authority")
	}
	r.installation = &a
	return nil
}

func (r *Runtime) metaAuthenticator(user Authenticator) Authenticator {
	if r.installation == nil || user == nil {
		return user
	}
	return installationAuth{*r.installation, user, &http.Client{Transport: &http.Transport{Proxy: nil}, Timeout: 6 * time.Second, CheckRedirect: func(*http.Request, []*http.Request) error { return http.ErrUseLastResponse }}}
}

func (a installationAuth) Authenticate(ctx context.Context, token string) (Principal, error) {
	denied := errors.New("installation identity denied")
	parts := strings.Split(token, ".")
	// Unverified fields select the verifier only. Never send user tokens to the workload endpoint.
	var claims struct {
		Issuer   string   `json:"iss"`
		Audience []string `json:"aud"`
	}
	if len(parts) != 3 {
		return a.user.Authenticate(ctx, token)
	}
	raw, e := base64.RawURLEncoding.DecodeString(parts[1])
	if e != nil || json.Unmarshal(raw, &claims) != nil || claims.Issuer != a.Issuer {
		return a.user.Authenticate(ctx, token)
	}
	if len(claims.Audience) != 1 || claims.Audience[0] != "urn:biziops:installation:identity:"+a.Organization+":"+a.Installation || len(token) > 8192 {
		return Principal{}, denied
	}
	req, e := http.NewRequestWithContext(ctx, "POST", a.Endpoint, nil)
	if e != nil {
		return Principal{}, denied
	}
	req.Header.Set("Authorization", "Bearer "+token)
	resp, e := a.client.Do(req)
	if e != nil {
		return Principal{}, denied
	}
	defer resp.Body.Close()
	var v struct{ Issuer, Organization, Installation, AccountUID, ServiceSubject string }
	b, e := io.ReadAll(io.LimitReader(resp.Body, 8193))
	if resp.StatusCode != 200 || e != nil || len(b) > 8192 || json.Unmarshal(b, &v) != nil || v.Issuer != a.Issuer || v.Organization != a.Organization || v.Installation != a.Installation || v.AccountUID == "" {
		return Principal{}, denied
	}
	data, _ := json.Marshal([]string{v.Issuer, v.Organization, v.Installation, v.AccountUID})
	if v.ServiceSubject != fmt.Sprintf("svc:%x", sha256.Sum256(data)) {
		return Principal{}, denied
	}
	return Principal{Subject: v.ServiceSubject, Organization: v.Organization, Role: "viewer"}, nil
}
