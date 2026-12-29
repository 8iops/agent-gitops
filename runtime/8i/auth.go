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
type pageKey struct{}
type workspace struct {
	Ref   string `json:"ref"`
	Label string `json:"label"`
}
type pageScope struct {
	requested     string
	organizations []workspace
}

// Only the first-party Hive handler can opt in. Verify the selected membership
// on every request, without modifying UserHub's account-wide active organization.
func WithHiveWorkspace(ctx context.Context, requested string) context.Context {
	return context.WithValue(ctx, pageKey{}, &pageScope{requested: requested})
}

type connectorKey struct{}

// A connector request can name a workspace the same way. It is not a Hive page, so it
// never opens the local node and device approval routes.
func withConnectorWorkspace(ctx context.Context, requested string) (context.Context, *pageScope) {
	scope := &pageScope{requested: requested}
	return context.WithValue(ctx, connectorKey{}, scope), scope
}

// errAuthority is an outage. The caller's sign-in may still be good.
var errAuthority = errors.New("organization authority unavailable")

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
		return Principal{}, errAuthority
	}
	defer res.Body.Close()
	if res.StatusCode >= 500 {
		return Principal{}, errAuthority
	}
	if res.StatusCode != 200 {
		return Principal{}, errors.New("organization denied")
	}
	var p Principal
	if a.IdentityRPC {
		var rows []struct {
			Organization string `json:"tenant_ref"`
			Role         string `json:"tenant_role"`
			Active       bool   `json:"is_active"`
			Label        string `json:"display_name"`
		}
		if json.NewDecoder(http.MaxBytesReader(nil, res.Body, 16384)).Decode(&rows) != nil {
			return p, errors.New("invalid organization context")
		}
		page, _ := ctx.Value(pageKey{}).(*pageScope)
		if page == nil {
			page, _ = ctx.Value(connectorKey{}).(*pageScope)
		}
		selected := ""
		if page != nil {
			selected = page.requested
			seen := map[string]bool{}
			for _, row := range rows {
				if !validPrincipal(Principal{verified.Subject, row.Organization, row.Role}) || seen[row.Organization] {
					return Principal{}, errors.New("invalid workspace membership")
				}
				seen[row.Organization] = true
				page.organizations = append(page.organizations, workspace{row.Organization, row.Label})
			}
			if selected == "" && seen["re8ch"] {
				selected = "re8ch"
			}
		}
		for _, row := range rows {
			if (selected == "" && row.Active) || (selected != "" && row.Organization == selected) {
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

// WithMerchantWorkspace selects the portal's fixed organization for this
// verification only. It grants no Hive scope and never changes the active tenant.
func WithMerchantWorkspace(ctx context.Context) context.Context {
	scoped, _ := withConnectorWorkspace(ctx, "re8ch")
	return scoped
}
