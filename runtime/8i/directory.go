package eighti

import (
	"bytes"
	"context"
	"encoding/json"
	"io"
	"net/http"
	"net/url"
	"strings"
	"time"
)

type directoryKey struct{}
type directoryReader func(context.Context, string) ([]directoryRow, bool)
type directoryRow struct {
	Ref       string     `json:"agent_ref"`
	Name      string     `json:"display_name"`
	Role      string     `json:"role_title"`
	Avatar    string     `json:"avatar_url"`
	State     string     `json:"state"`
	Activity  string     `json:"activity_category"`
	Started   *time.Time `json:"status_started_at"`
	Heartbeat *time.Time `json:"heartbeat_at"`
	Status    string     `json:"public_status_url"`
	Work      string     `json:"public_work_url"`
}

// Only the authenticated request to the configured identity resolver can
// read a sibling RPC. Never put the bearer in Principal or a session.
func directoryContext(ctx context.Context, auth Authenticator, authorization string) context.Context {
	a, ok := auth.(*OIDC)
	if !ok || !a.IdentityRPC || !strings.HasPrefix(authorization, "Bearer ") {
		return ctx
	}
	u, err := url.Parse(a.resolver)
	if err != nil || u.Scheme != "https" || u.Host == "" || u.User != nil || u.RawQuery != "" || u.Fragment != "" || u.EscapedPath() != "/identity/rest/v1/rpc/my_tenant_runtime_contexts" {
		return ctx
	}
	u.Path = "/identity/rest/v1/rpc/my_tenant_agent_directory"
	read := directoryReader(func(ctx context.Context, tenant string) ([]directoryRow, bool) {
		body, _ := json.Marshal(map[string]string{"p_expected_tenant": tenant})
		req, err := http.NewRequestWithContext(ctx, http.MethodPost, u.String(), bytes.NewReader(body))
		if err != nil {
			return nil, false
		}
		req.Header.Set("Authorization", authorization)
		req.Header.Set("Content-Type", "application/json")
		res, err := a.client.Do(req)
		if err != nil {
			return nil, false
		}
		defer res.Body.Close()
		if res.StatusCode != http.StatusOK {
			return nil, false
		}
		var rows []directoryRow
		data, err := io.ReadAll(http.MaxBytesReader(nil, res.Body, 1<<20))
		if err != nil || json.Unmarshal(data, &rows) != nil || rows == nil {
			return nil, false
		}
		return rows, true
	})
	return context.WithValue(ctx, directoryKey{}, read)
}

func directoryResult(ctx context.Context, tenant string, native []map[string]any) map[string]any {
	result := map[string]any{"organizationRef": tenant, "agents": native}
	read, ok := ctx.Value(directoryKey{}).(directoryReader)
	if !ok {
		return result
	}
	rows, ok := read(ctx, tenant)
	if !ok {
		result["directoryPartial"] = true
		return result
	}
	seen := map[string]bool{}
	for _, r := range native {
		seen[r["agentRef"].(string)] = true
	}
	for _, r := range rows {
		if r.Ref == "" || seen[r.Ref] {
			continue
		}
		seen[r.Ref] = true
		native = append(native, map[string]any{"agentRef": r.Ref, "displayName": r.Name, "avatarUrl": r.Avatar, "roleTitle": r.Role, "state": r.State, "activityCategory": r.Activity, "heartbeatAt": r.Heartbeat, "statusStartedAt": r.Started, "publicStatusUrl": r.Status, "publicWorkUrl": r.Work})
	}
	result["agents"] = native
	return result
}

// Centurion reports to Hive. Keep the directory's role and artwork, but never
// use retired snapshots as liveness evidence or manufacture a sender grant.
func (r *Runtime) centurionDirectory(ctx context.Context, result map[string]any) error {
	rows, err := r.s.db.QueryContext(ctx, `SELECT r.agent_ref,r.label,h.seen_at,r.expires_at,
 CASE WHEN h.seen_at IS NULL OR h.seen_at<=now()-interval '10 minutes' THEN 'offline'
 ELSE coalesce((SELECT CASE t.state WHEN 'deferred' THEN 'degraded' WHEN 'working' THEN 'working' ELSE 'idle' END
 FROM eighti.inbox_messages m JOIN eighti.hive_turns t USING(message_ref)
 WHERE m.tenant=r.tenant AND m.route_ref=r.route_ref AND m.acked_at IS NULL
 ORDER BY t.updated_at DESC LIMIT 1),'idle') END`+centurionRoutes, r.public.Organization)
	if err != nil {
		return err
	}
	defer rows.Close()
	agents := result["agents"].([]map[string]any)
	index := make(map[string]map[string]any)
	for _, a := range agents {
		index[a["agentRef"].(string)] = a
	}
	for rows.Next() {
		var ref, label, state string
		var seen *time.Time
		var expiry time.Time
		if err = rows.Scan(&ref, &label, &seen, &expiry, &state); err != nil {
			return err
		}
		a := index[ref]
		if a == nil {
			a = map[string]any{"agentRef": ref}
			agents = append(agents, a)
		}
		a["displayName"], a["heartbeatAt"], a["state"], a["expiresAt"] = label, seen, state, expiry
		a["activityCategory"] = "none"
		delete(a, "statusStartedAt")
		delete(a, "publicStatusUrl")
		delete(a, "publicWorkUrl")
	}
	result["agents"] = agents
	return rows.Err()
}
