package eighti

import (
	"context"
	"encoding/json"
	"strings"

	"github.com/go-jose/go-jose/v4"
)

// MerchantInvocation pins a single re8ch account, subject, audience and action.
// A catalog delegation carries a scope, never an organization role.
func MerchantInvocation(raw, origin, workspace, subject, action string) (Authenticator, error) {
	var pins struct {
		Issuer, Binding, Tool string
		JWKS                  jose.JSONWebKeySet
	}
	if json.Unmarshal([]byte(raw), &pins) != nil || workspace != "A" && workspace != "B" || !directoryID.MatchString(subject) ||
		action != "home" && action != "open" && action != "observe" || pins.Tool != "tool://re8ch/merchant-"+strings.ToLower(workspace) {
		return nil, denyDirectory
	}
	authority := directoryAuthority{Issuer: pins.Issuer, Audience: origin, Tenant: "re8ch", Owner: "re8ch", JWKS: pins.JWKS, Binding: pins.Binding}
	if err := authority.validatePins(); err != nil {
		return nil, err
	}
	return merchantAuth{authority, pins.Tool, "merchant." + strings.ToLower(workspace) + "." + action, subject}, nil
}

type merchantAuth struct {
	authority            directoryAuthority
	tool, scope, subject string
}

func (m merchantAuth) Authenticate(_ context.Context, token string) (Principal, error) {
	p, err := m.authority.verify(token, m.authority.Binding, m.tool, m.scope)
	if err != nil || p.Subject != m.subject || p.Organization != m.authority.Tenant {
		return Principal{}, denyDirectory
	}
	return p, nil
}
