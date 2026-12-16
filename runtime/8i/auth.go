package eighti

import (
	"context"
	"encoding/json"
	"errors"
	"fmt"
	"github.com/coreos/go-oidc/v3/oidc"
	"net/http"
	"net/url"
	"strings"
	"time"
)

type Principal struct {
	Subject      string `json:"subject"`
	Organization string `json:"organization"`
	Role         string `json:"role"`
}
type Authenticator interface {
	Authenticate(context.Context, string) (Principal, error)
}
type OIDC struct {
	verifier    *oidc.IDTokenVerifier
	resolver    string
	client      *http.Client
	IdentityRPC bool
}

// Resolver is a trusted customer identity capability, not a caller-supplied org claim.
// It receives the validated bearer and returns subject/organization/role after membership checks.
func NewOIDC(ctx context.Context, issuer, audience, resolver string) (*OIDC, error) {
	for _, s := range []string{issuer, resolver} {
		u, e := url.Parse(s)
		if e != nil || u.Scheme != "https" || u.Host == "" || u.User != nil || u.Fragment != "" {
			return nil, errors.New("OIDC issuer and organization resolver require HTTPS")
		}
	}
	if audience == "" {
		return nil, errors.New("OIDC audience required")
	}
	client := &http.Client{Timeout: 5 * time.Second, CheckRedirect: func(*http.Request, []*http.Request) error { return http.ErrUseLastResponse }}
	ctx = oidc.ClientContext(ctx, client)
	provider, e := oidc.NewProvider(ctx, issuer)
	if e != nil {
		return nil, e
	}
	return &OIDC{verifier: provider.Verifier(&oidc.Config{ClientID: audience}), resolver: resolver, client: client, IdentityRPC: true}, nil
}
func (a *OIDC) Authenticate(ctx context.Context, token string) (Principal, error) {
	verified, e := a.verifier.Verify(ctx, token)
	if e != nil || strings.HasPrefix(verified.Subject, "svc:") {
		return Principal{}, errors.New("invalid identity")
	}
	req, e := http.NewRequestWithContext(ctx, "POST", a.resolver, strings.NewReader("{}"))
	if e != nil {
		return Principal{}, e
	}
	req.Header.Set("Authorization", "Bearer "+token)
	req.Header.Set("Content-Type", "application/json")
	res, e := a.client.Do(req)
	if e != nil {
		return Principal{}, errors.New("organization authority unavailable")
	}
	defer res.Body.Close()
	if res.StatusCode != 200 {
		return Principal{}, errors.New("organization denied")
	}
	var p Principal
	if a.IdentityRPC {
		var rows []struct {
			Organization string `json:"tenant_ref"`
			Role         string `json:"tenant_role"`
			Active       bool   `json:"is_active"`
		}
		if json.NewDecoder(http.MaxBytesReader(nil, res.Body, 16384)).Decode(&rows) != nil {
			return p, errors.New("invalid organization context")
		}
		for _, row := range rows {
			if row.Active {
				if p.Organization != "" {
					return Principal{}, errors.New("ambiguous active organization")
				}
				p = Principal{Subject: verified.Subject, Organization: row.Organization, Role: row.Role}
			}
		}
		if !validPrincipal(p) {
			return Principal{}, errors.New("organization unavailable")
		}
		return p, nil
	}
	if e = json.NewDecoder(http.MaxBytesReader(nil, res.Body, 16384)).Decode(&p); e != nil {
		return p, errors.New("invalid organization response")
	}
	if p.Subject == "" || p.Subject != verified.Subject || !tenantName.MatchString(p.Organization) || (p.Role != "viewer" && p.Role != "operator" && p.Role != "admin") {
		return Principal{}, fmt.Errorf("invalid organization binding")
	}
	return p, nil
}

type principalKey struct{}

func principal(ctx context.Context) Principal {
	p, _ := ctx.Value(principalKey{}).(Principal)
	return p
}
