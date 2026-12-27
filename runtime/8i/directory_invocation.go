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
	Consumers                                                             []readConsumer `json:",omitempty"`
}

// A consumer can be approved for either read independently. No meta operations.
type readConsumer struct {
	Tenant, Binding, CatalogBinding string
}

var bindingName = regexp.MustCompile("^toolbind_[0-9a-f]{32}$")

func (a directoryAuthority) validConsumers() bool {
	if len(a.Consumers) == 0 {
		return true
	}
	if a.Owner != "8iops" {
		return false
	}
	tenants := map[string]bool{a.Tenant: true, a.Owner: true, "admin": true}
	bindings := map[string]bool{a.Binding: true, a.MetaBinding: true, a.CatalogBinding: true}
	for _, p := range a.Consumers {
		if !tenantName.MatchString(p.Tenant) || tenants[p.Tenant] || (p.Binding == "" && p.CatalogBinding == "") ||
			(p.CatalogBinding != "" && a.CatalogBinding == "") {
			return false
		}
		tenants[p.Tenant] = true
		for _, id := range []string{p.Binding, p.CatalogBinding} {
			if id == "" {
				continue
			}
			if !bindingName.MatchString(id) || bindings[id] {
				return false
			}
			bindings[id] = true
		}
	}
	return true
}

func (a directoryAuthority) readPins(tenant string) (readConsumer, bool) {
	if tenant == a.Tenant {
		return readConsumer{a.Tenant, a.Binding, a.CatalogBinding}, true
	}
	for _, p := range a.Consumers {
		if p.Tenant == tenant {
			return p, true
		}
	}
	return readConsumer{}, false
}

// Select additional pins only after signature verification, using the signed tenant.
func (a directoryAuthority) matchesBinding(c *directoryClaims, binding, tool string) bool {
	if c.Tenant == a.Tenant {
		return binding != "" && c.Binding == binding
	}
	p, ok := a.readPins(c.Tenant)
	if !ok || c.Binding == "" {
		return false
	}
	switch tool {
	case "tool://8iops/agent-directory":
		return c.Binding == p.Binding
	case "tool://8iops/tool-catalog":
		return c.Binding == p.CatalogBinding
	}
	return false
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
		c.Owner != a.Owner || c.Tool != tool || !a.matchesBinding(c, binding, tool) ||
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
	if json.Unmarshal([]byte(config), &a) != nil || a.validatePins() != nil {
		return nil, denyDirectory
	}
	read := r.endpoint(a, func(ctx context.Context, _ *http.Request, p Principal) (any, error) { return r.agents(ctx, p) })
	var meta http.Handler
	if a.MetaBinding != "" {
		if a.MetaBinding == a.Binding || !bindingName.MatchString(a.MetaBinding) {
			return nil, denyDirectory
		}
		meta = r.endpoint(metaAuthority{a}, r.metaOperation)
	}
	var catalog http.Handler
	if a.CatalogBinding != "" {
		if a.CatalogBinding == a.Binding || a.CatalogBinding == a.MetaBinding || !bindingName.MatchString(a.CatalogBinding) {
			return nil, denyDirectory
		}
		catalog = r.endpoint(catalogReadAuthority{a}, r.readCatalog)
	}
	return directoryDispatch(native, read, meta, catalog), nil
}

func (a directoryAuthority) validatePins() error {
	if !tenantName.MatchString(a.Tenant) || !tenantName.MatchString(a.Owner) ||
		!bindingName.MatchString(a.Binding) || len(a.JWKS.Keys) == 0 || !a.validConsumers() {
		return denyDirectory
	}
	for _, k := range a.JWKS.Keys {
		key, ok := k.Key.(*rsa.PublicKey)
		if !ok || key.N.BitLen() < 2048 || k.KeyID == "" || len(a.JWKS.Key(k.KeyID)) != 1 || (k.Algorithm != "" && k.Algorithm != "RS256") || (k.Use != "" && k.Use != "sig") {
			return denyDirectory
		}
	}
	for _, v := range []string{a.Issuer, a.Audience} {
		u, err := url.Parse(v)
		if err != nil || u.Scheme != "https" || u.Hostname() == "" || u.User != nil || u.RawQuery != "" || u.Fragment != "" || (v == a.Audience && v != "https://"+u.Host) {
			return denyDirectory
		}
	}
	return nil
}
