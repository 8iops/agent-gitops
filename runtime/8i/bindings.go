package eighti

import (
	"context"
	"encoding/json"
	"errors"
	stalwart "github.com/8iops/agent-gitops/runtime/stalwart-adapter"
	"io"
	"net/http"
	"os"
	"regexp"
	"strings"
	"syscall"
	"time"
)

// CredentialProjection is private customer custody. It is never an API body or
// operation result. Runtime only reads approved exact reference-to-path mappings.
type CredentialProjection struct {
	CredentialRef     string    `json:"credentialRef"`
	Tenant            string    `json:"tenant"`
	Subject           string    `json:"subject"`
	Origin            string    `json:"origin"`
	AccountID         string    `json:"accountId"`
	ExpiresAt         time.Time `json:"expiresAt"`
	CredentialType    string    `json:"credentialType"`
	AccessToken       string    `json:"accessToken,omitempty"`
	Username          string    `json:"username,omitempty"`
	Password          string    `json:"password,omitempty"`
	Scopes            []string  `json:"scopes"`
	ManagementDomains []string  `json:"managementDomains,omitempty"`
}
type Connection struct {
	Ref           string    `json:"connectionRef"`
	CredentialRef string    `json:"credentialRef"`
	AccountID     string    `json:"accountId"`
	State         string    `json:"state"`
	Scopes        []string  `json:"scopes"`
	ExpiresAt     time.Time `json:"expiresAt"`
}

var credentialReference = regexp.MustCompile(`^credential://stalwart/([a-z0-9][a-z0-9_-]{0,127})/[a-f0-9]{32}$`)

func privateProjection(path string) (CredentialProjection, error) {
	var data CredentialProjection
	fd, e := syscall.Open(path, syscall.O_RDONLY|syscall.O_NOFOLLOW, 0)
	if e != nil {
		return data, errors.New("custody unavailable")
	}
	file := os.NewFile(uintptr(fd), path)
	defer file.Close()
	stat, e := file.Stat()
	if e != nil || !stat.Mode().IsRegular() || stat.Mode().Perm()&0077 != 0 || stat.Size() > 16384 {
		return data, errors.New("unsafe custody file")
	}
	owner, ok := stat.Sys().(*syscall.Stat_t)
	if !ok || owner.Uid != uint32(os.Geteuid()) {
		return data, errors.New("custody owner mismatch")
	}
	decoder := json.NewDecoder(io.LimitReader(file, 16385))
	decoder.DisallowUnknownFields()
	if decoder.Decode(&data) != nil || decoder.Decode(new(any)) != io.EOF {
		return data, errors.New("invalid custody projection")
	}
	return data, nil
}
func (r *Runtime) credential(p Principal, ref string) (CredentialProjection, error) {
	var zero CredentialProjection
	if r.stalwart == nil {
		return zero, errors.New("component unavailable")
	}
	match := credentialReference.FindStringSubmatch(ref)
	if len(match) != 2 || match[1] != p.Organization {
		return zero, errors.New("credential reference denied")
	}
	path, ok := r.stalwart.CredentialFiles[ref]
	if !ok {
		return zero, errors.New("credential not projected")
	}
	data, e := privateProjection(path)
	if e != nil {
		return zero, e
	}
	if data.CredentialRef != ref || data.Tenant != p.Organization || data.Subject != p.Subject || data.Origin != r.stalwart.Origin || data.AccountID == "" || !data.ExpiresAt.After(time.Now().Add(time.Minute)) {
		return zero, errors.New("credential binding mismatch")
	}
	if data.CredentialType == "stalwart-app-password-v1" {
		if data.AccessToken != "" || data.Username == "" || !strings.HasPrefix(data.Password, "app_") {
			return zero, errors.New("invalid app password binding")
		}
	} else if data.CredentialType == "oauth-access-token" {
		if data.AccessToken == "" || data.Username != "" || data.Password != "" {
			return zero, errors.New("invalid bearer binding")
		}
	} else {
		return zero, errors.New("unsupported credential type")
	}
	return data, nil
}
func subset(want, have []string) bool {
	allowed := map[string]bool{}
	for _, s := range have {
		allowed[s] = true
	}
	for _, s := range want {
		if !allowed[s] {
			return false
		}
	}
	return true
}
func (r *Runtime) registerConnection(ctx context.Context, p Principal, ref string, scopes []string) (Connection, error) {
	data, e := r.credential(p, ref)
	if e != nil || len(scopes) == 0 || !subset(scopes, data.Scopes) {
		return Connection{}, fail(403, "credential_binding_denied")
	}
	connection := Connection{Ref: "collaboration://" + strings.TrimPrefix(randomID(""), ""), CredentialRef: ref, AccountID: data.AccountID, State: "Ready", Scopes: scopes, ExpiresAt: data.ExpiresAt}
	raw, _ := json.Marshal(scopes)
	_, e = r.s.db.ExecContext(ctx, `INSERT INTO eighti.collaboration_connections(ref,tenant,subject,provider_credential_ref,scopes,state,account_id,expires_at) VALUES($1,$2,$3,$4,$5::jsonb,'Ready',$6,$7)`, connection.Ref, p.Organization, p.Subject, ref, string(raw), data.AccountID, data.ExpiresAt)
	return connection, e
}
func (r *Runtime) resolveBinding(ctx context.Context, p Principal, ref string) (providerAccess, error) {
	var result providerAccess
	var connection Connection
	var raw []byte
	if !regexp.MustCompile(`^collaboration://[a-f0-9]{32}$`).MatchString(ref) {
		return result, errors.New("invalid connection reference")
	}
	e := r.s.db.QueryRowContext(ctx, `SELECT ref,provider_credential_ref,scopes,state,account_id,expires_at FROM eighti.collaboration_connections WHERE ref=$1 AND tenant=$2 AND subject=$3`, ref, p.Organization, p.Subject).Scan(&connection.Ref, &connection.CredentialRef, &raw, &connection.State, &connection.AccountID, &connection.ExpiresAt)
	if e != nil || connection.State != "Ready" || !connection.ExpiresAt.After(time.Now()) || json.Unmarshal(raw, &connection.Scopes) != nil {
		return result, errors.New("binding unavailable")
	}
	source, e := r.credential(p, connection.CredentialRef)
	if e != nil || source.AccountID != connection.AccountID || !subset(connection.Scopes, source.Scopes) {
		return result, errors.New("fresh credential mismatch")
	}
	expiry := source.ExpiresAt
	if connection.ExpiresAt.Before(expiry) {
		expiry = connection.ExpiresAt
	}
	result.Connection = ref
	result.Access = stalwart.Access{Tenant: p.Organization, Subject: p.Subject, AccountID: source.AccountID, CredentialRef: ref, Bearer: source.AccessToken, Username: source.Username, Password: source.Password, Scopes: connection.Scopes, ExpiresAt: expiry}
	result.Management = p.Role == "admin" && subset([]string{"admin.manage"}, connection.Scopes)
	if result.Management {
		result.ManagementDomains = source.ManagementDomains
	}
	return result, nil
}

func (r *Runtime) connectionRoutes(mux *http.ServeMux, auth Authenticator) {
	mux.Handle("POST /v1/connections", r.endpoint(auth, func(ctx context.Context, req *http.Request, p Principal) (any, error) {
		var in struct {
			CredentialRef string   `json:"credentialRef"`
			Scopes        []string `json:"scopes"`
		}
		if e := decode(req, &in); e != nil {
			return nil, e
		}
		if subset([]string{"admin.manage"}, in.Scopes) && p.Role != "admin" {
			return nil, fail(403, "management_denied")
		}
		return r.registerConnection(ctx, p, in.CredentialRef, in.Scopes)
	}))
	mux.Handle("GET /v1/connections", r.endpoint(auth, func(ctx context.Context, _ *http.Request, p Principal) (any, error) {
		list, err := r.ownConnections(ctx, p)
		return map[string]any{"connections": list}, err
	}))
	mux.Handle("POST /v1/connections/revoke", r.endpoint(auth, func(ctx context.Context, req *http.Request, p Principal) (any, error) {
		var in struct {
			ConnectionRef string `json:"connectionRef"`
		}
		if e := decode(req, &in); e != nil {
			return nil, e
		}
		if !regexp.MustCompile(`^collaboration://[a-f0-9]{32}$`).MatchString(in.ConnectionRef) {
			return nil, fail(404, "connection_unavailable")
		}
		result, e := r.s.db.ExecContext(ctx, `UPDATE eighti.collaboration_connections SET state='Revoked' WHERE ref=$1 AND tenant=$2 AND subject=$3`, in.ConnectionRef, p.Organization, p.Subject)
		if e != nil {
			return nil, e
		}
		n, _ := result.RowsAffected()
		if n != 1 {
			return nil, fail(404, "connection_unavailable")
		}
		return map[string]any{"connectionRef": in.ConnectionRef, "state": "Revoked"}, nil
	}))
}

func (r *Runtime) ownConnections(ctx context.Context, p Principal) ([]Connection, error) {
	rows, e := r.s.db.QueryContext(ctx, `SELECT ref,provider_credential_ref,account_id,state,scopes,expires_at FROM eighti.collaboration_connections WHERE tenant=$1 AND subject=$2 ORDER BY ref`, p.Organization, p.Subject)
	if e != nil {
		return nil, e
	}
	defer rows.Close()
	list := []Connection{}
	for rows.Next() {
		var item Connection
		var raw []byte
		if e = rows.Scan(&item.Ref, &item.CredentialRef, &item.AccountID, &item.State, &raw, &item.ExpiresAt); e != nil {
			return nil, e
		}
		if json.Unmarshal(raw, &item.Scopes) != nil {
			return nil, fail(503, "binding_invalid")
		}
		list = append(list, item)
	}
	return list, rows.Err()
}
