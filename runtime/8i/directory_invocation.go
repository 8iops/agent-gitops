package eighti

import (
	"context"
	"crypto/rsa"
	"encoding/base64"
	"encoding/json"
	"errors"
	"net/http"
	"net/url"
	"regexp"
	"strings"
	"time"

	"github.com/go-jose/go-jose/v4"
	"github.com/go-jose/go-jose/v4/jwt"
)

// Operator-owned public pins. Removal or rotation requires an updated deployment.
type directoryAuthority struct {
	Issuer, Audience, Owner, Tenant, Binding, MetaBinding, CatalogBinding string
	JWKS                                                                  jose.JSONWebKeySet
}
type directoryClaims struct {
	jwt.Claims
	Tenant  string   `json:"active_org_ref"`
	Owner   string   `json:"owner_org_ref"`
	Tool    string   `json:"tool_ref"`
	Binding string   `json:"binding_ref"`
	Scopes  []string `json:"scopes"`
}

var directoryID = regexp.MustCompile("^[a-f0-9]{8}-[a-f0-9]{4}-[a-f0-9]{4}-[a-f0-9]{4}-[a-f0-9]{12}$")
var denyDirectory = errors.New("directory delegation rejected")

func (a directoryAuthority) Authenticate(_ context.Context, raw string) (Principal, error) {
	return a.verify(raw, a.Binding, "tool://8iops/agent-directory", "agents.read")
}

type catalogReadAuthority struct{ directoryAuthority }

func (a catalogReadAuthority) Authenticate(_ context.Context, raw string) (Principal, error) {
	if a.CatalogBinding == "" || a.CatalogBinding == a.Binding || a.CatalogBinding == a.MetaBinding {
		return Principal{}, denyDirectory
	}
	return a.verify(raw, a.CatalogBinding, "tool://8iops/tool-catalog", "catalog.read")
}

type metaAuthority struct{ directoryAuthority }

func (a metaAuthority) Authenticate(_ context.Context, raw string) (Principal, error) {
	if a.MetaBinding == "" || a.MetaBinding == a.Binding {
		return Principal{}, denyDirectory
	}
	return a.verify(raw, a.MetaBinding, "tool://8iops/agent-meta", "agents.self.manage")
}

func (a directoryAuthority) verify(raw, binding, tool, scope string) (Principal, error) {
	return a.verifyInto(raw, binding, tool, scope, &directoryClaims{})
}
func (a directoryAuthority) verifyInto(raw, binding, tool, scope string, c *directoryClaims) (Principal, error) {
	token, err := jwt.ParseSigned(raw, []jose.SignatureAlgorithm{jose.RS256})
	if err != nil || len(token.Headers) != 1 || token.Headers[0].KeyID == "" {
		return Principal{}, denyDirectory
	}
	keys := a.JWKS.Key(token.Headers[0].KeyID)
	if len(keys) != 1 {
		return Principal{}, denyDirectory
	}

	now := time.Now()
	if token.Claims(keys[0].Key, c) != nil || c.ValidateWithLeeway(jwt.Expected{Issuer: a.Issuer, Time: now}, 0) != nil ||
		len(c.Audience) != 1 || c.Audience[0] != a.Audience || c.Subject == "00000000-0000-0000-0000-000000000000" || !directoryID.MatchString(c.Subject) || !directoryID.MatchString(c.ID) ||
		c.IssuedAt == nil || c.Expiry == nil || !c.Expiry.Time().After(now) || c.Expiry.Time().Sub(c.IssuedAt.Time()) > 300*time.Second ||
		c.Tenant != a.Tenant || c.Owner != a.Owner || c.Binding != binding || c.Tool != tool ||
		len(c.Scopes) != 1 || c.Scopes[0] != scope {
		return Principal{}, denyDirectory
	}
	return Principal{Subject: c.Subject, Organization: c.Tenant, Role: "viewer"}, nil
}

// Unverified hints only select a stricter verifier. They never grant identity.
func directoryDispatch(native, delegated, meta, catalog http.Handler) http.Handler {
	return http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		h := r.Header.Values("Authorization")
		if len(h) > 1 {
			w.WriteHeader(http.StatusBadRequest)
			return
		}
		if len(h) == 1 && len(h[0]) <= 16384 {
			parts := strings.Split(h[0], ".")
			if len(parts) == 3 {
				data, _ := base64.RawURLEncoding.DecodeString(parts[1])
				var hints map[string]json.RawMessage
				if json.Unmarshal(data, &hints) == nil && (hints["binding_ref"] != nil || hints["tool_ref"] != nil) {
					if meta != nil && r.Method == "POST" && r.URL.RequestURI() == "/v1/meta/operations" {
						meta.ServeHTTP(w, r)
						return
					}
					if catalog != nil && r.Method == "GET" && r.URL.RequestURI() == "/v1/catalog" && r.ContentLength == 0 {
						catalog.ServeHTTP(w, r)
						return
					}
					if r.Method != "GET" || r.URL.RequestURI() != "/v1/agents" || r.ContentLength != 0 {
						w.WriteHeader(http.StatusForbidden)
						return
					}
					delegated.ServeHTTP(w, r)
					return
				}
			}
		}
		native.ServeHTTP(w, r)
	})
}

// WithDirectoryInvocation keeps the normal OIDC path unchanged when disabled.
func (r *Runtime) WithDirectoryInvocation(native http.Handler, config string) (http.Handler, error) {
	if config == "" {
		return native, nil
	}
	var a directoryAuthority
	if json.Unmarshal([]byte(config), &a) != nil || !tenantName.MatchString(a.Tenant) || !tenantName.MatchString(a.Owner) ||
		!regexp.MustCompile("^toolbind_[0-9a-f]{32}$").MatchString(a.Binding) || len(a.JWKS.Keys) == 0 {
		return nil, denyDirectory
	}
	for _, k := range a.JWKS.Keys {
		key, ok := k.Key.(*rsa.PublicKey)
		if !ok || key.N.BitLen() < 2048 || k.KeyID == "" || len(a.JWKS.Key(k.KeyID)) != 1 || (k.Algorithm != "" && k.Algorithm != "RS256") || (k.Use != "" && k.Use != "sig") {
			return nil, denyDirectory
		}
	}
	for _, v := range []string{a.Issuer, a.Audience} {
		u, err := url.Parse(v)
		if err != nil || u.Scheme != "https" || u.Hostname() == "" || u.User != nil || u.RawQuery != "" || u.Fragment != "" || (v == a.Audience && v != "https://"+u.Host) {
			return nil, denyDirectory
		}
	}
	read := r.endpoint(a, func(ctx context.Context, _ *http.Request, p Principal) (any, error) { return r.agents(ctx, p) })
	var meta http.Handler
	if a.MetaBinding != "" {
		if a.MetaBinding == a.Binding || !regexp.MustCompile("^toolbind_[0-9a-f]{32}$").MatchString(a.MetaBinding) {
			return nil, denyDirectory
		}
		meta = r.endpoint(metaAuthority{a}, r.metaOperation)
	}
	var catalog http.Handler
	if a.CatalogBinding != "" {
		if a.CatalogBinding == a.Binding || a.CatalogBinding == a.MetaBinding || !regexp.MustCompile("^toolbind_[0-9a-f]{32}$").MatchString(a.CatalogBinding) {
			return nil, denyDirectory
		}
		catalog = r.endpoint(catalogReadAuthority{a}, r.readCatalog)
	}
	return directoryDispatch(native, read, meta, catalog), nil
}
