package eighti

import (
	"context"
	"encoding/json"
	"net/http"
	"regexp"
	"time"
)

type Connection struct {
	Ref           string    `json:"connectionRef"`
	CredentialRef string    `json:"credentialRef"`
	AccountID     string    `json:"accountId"`
	State         string    `json:"state"`
	Scopes        []string  `json:"scopes"`
	ExpiresAt     time.Time `json:"expiresAt"`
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
