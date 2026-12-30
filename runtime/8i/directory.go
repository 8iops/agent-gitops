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

// Both directories use the same authenticated check-in window and route scope.
const centurionPresenceSQL = `SELECT r.agent_ref,r.label,h.seen_at,coalesce(h.seen_at>now()-interval '10 minutes',false) AS available
 FROM eighti.inbox_routes r LEFT JOIN eighti.hive_presence h USING(tenant,route_ref)
 WHERE r.tenant=$1 AND r.route_kind='agent' AND r.agent_ref LIKE 'centurion-%' AND r.route_ref='direct:'||r.agent_ref AND r.expires_at>now()
 ORDER BY r.agent_ref LIMIT 200`

func (r *Runtime) mergeCenturions(ctx context.Context, tenant string, result map[string]any) error {
	var installed bool
	if err := r.s.db.QueryRowContext(ctx, "SELECT to_regclass('eighti.hive_presence') IS NOT NULL").Scan(&installed); err != nil || !installed {
		return err
	}
	rows, err := r.s.db.QueryContext(ctx, centurionPresenceSQL, tenant)
	if err != nil {
		return err
	}
	defer rows.Close()
	agents := result["agents"].([]map[string]any)
	byRef := make(map[string]map[string]any, len(agents))
	for _, a := range agents {
		byRef[a["agentRef"].(string)] = a
	}
	for rows.Next() {
		var ref, label string
		var seen *time.Time
		var available bool
		if err := rows.Scan(&ref, &label, &seen, &available); err != nil {
			return err
		}
		a := byRef[ref]
		if a == nil {
			a = map[string]any{"agentRef": ref, "displayName": label}
			agents = append(agents, a)
		}
		// A check-in proves reachability only. Legacy activity and transition times
		// may belong to a retired session.
		state := "offline"
		if available {
			state = "idle"
		}
		delete(a, "publicWorkUrl")
		delete(a, "publicStatusUrl")
		a["state"], a["activityCategory"], a["heartbeatAt"], a["statusStartedAt"] = state, "none", seen, nil
	}
	result["agents"] = agents
	return rows.Err()
}
