package stalwart

import (
	"encoding/json"
	"errors"
	"net"
	"net/http"
	"net/url"
)

// Principal is verified by the product gateway; it is not taken from request JSON.
type Principal struct {
	Tenant, Subject string
	Service         bool
	PlatformAdmin   bool
}
type identity = Principal

// Access is freshly resolved by a customer-owned credential provider. Secrets
// never appear in the public API or installation record.
type Access = collaborationDataAccess
type Client = collaborationDataClient
type Content = collaborationDataContent

func configuredOrigin(raw string) (string, error) {
	u, err := url.Parse(raw)
	if err != nil {
		return "", errors.New("invalid configured provider")
	}
	if u.Scheme != "https" && !(u.Scheme == "http" && net.ParseIP(u.Hostname()) != nil && net.ParseIP(u.Hostname()).IsLoopback()) {
		return "", errors.New("HTTPS provider origin required")
	}
	return raw, nil
}
func New(principal Principal, access Access, origin string) (*Client, error) {
	return newCollaborationDataClient(principal, access, origin)
}
func writeJSON(w http.ResponseWriter, status int, value any) {
	w.Header().Set("Content-Type", "application/json")
	w.WriteHeader(status)
	_ = json.NewEncoder(w).Encode(value)
}
