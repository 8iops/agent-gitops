package eighti

import (
	"context"
	"crypto/sha256"
	"encoding/hex"
	"encoding/json"
	"net/http"
	"strings"
	"time"
	"unicode/utf8"
)

type presenceInput struct {
	SessionRef       string `json:"sessionRef"`
	DisplayName      string `json:"displayName"`
	ActivityCategory string `json:"activityCategory"`
	ReportedState    string `json:"reportedState"`
}

// External identifiers are namespaced by a freshly authenticated organization
// and subject. They are never accepted as a principal or stored in cleartext.
func presenceRef(p Principal, external string) (string, error) {
	if utf8.RuneCountInString(external) < 8 || utf8.RuneCountInString(external) > 256 || !utf8.ValidString(external) || strings.ContainsAny(external, "\x00\r\n") {
		return "", fail(400, "invalid_session_reference")
	}
	raw, _ := json.Marshal([]string{p.Organization, p.Subject, external})
	hash := sha256.Sum256(raw)
	return "presence_" + hex.EncodeToString(hash[:]), nil
}
func (r *Runtime) presenceRoutes(mux *http.ServeMux, auth Authenticator) {
	mux.Handle("POST /v1/presence/upsert", r.endpoint(auth, func(ctx context.Context, req *http.Request, p Principal) (any, error) {
		var in presenceInput
		if e := decode(req, &in); e != nil {
			return nil, e
		}
		ref, e := presenceRef(p, in.SessionRef)
		if e != nil {
			return nil, e
		}
		states := map[string]bool{"idle": true, "working": true, "waiting": true, "degraded": true, "offline": true}
		if utf8.RuneCountInString(in.DisplayName) < 1 || utf8.RuneCountInString(in.DisplayName) > 80 || strings.TrimSpace(in.DisplayName) == "" || strings.ContainsRune(in.DisplayName, 0) || !(activityCategories[in.ActivityCategory] || in.ActivityCategory == "none") || !states[in.ReportedState] {
			return nil, fail(400, "invalid_presence")
		}
		var expires, heartbeat, started time.Time
		e = r.s.db.QueryRowContext(ctx, `INSERT INTO eighti.agent_sessions(session_ref,tenant,subject,display_name,activity_category,reported_state,expires_at) VALUES($1,$2,$3,$4,$5,$6,now()+interval '10 minutes') ON CONFLICT(session_ref) DO UPDATE SET display_name=excluded.display_name,activity_category=excluded.activity_category,reported_state=excluded.reported_state,status_started_at=CASE WHEN eighti.agent_sessions.reported_state<>excluded.reported_state THEN now() ELSE eighti.agent_sessions.status_started_at END,heartbeat_at=now(),expires_at=excluded.expires_at WHERE eighti.agent_sessions.tenant=excluded.tenant AND eighti.agent_sessions.subject=excluded.subject RETURNING expires_at,heartbeat_at,status_started_at`, ref, p.Organization, p.Subject, in.DisplayName, in.ActivityCategory, in.ReportedState).Scan(&expires, &heartbeat, &started)
		if e != nil {
			return nil, e
		}
		return map[string]any{"published": true, "agentRef": ref, "expiresAt": expires, "heartbeatAt": heartbeat, "statusStartedAt": started, "state": in.ReportedState}, nil
	}))
	mux.Handle("POST /v1/presence/end", r.endpoint(auth, func(ctx context.Context, req *http.Request, p Principal) (any, error) {
		var in struct {
			SessionRef string `json:"sessionRef"`
		}
		if e := decode(req, &in); e != nil {
			return nil, e
		}
		ref, e := presenceRef(p, in.SessionRef)
		if e != nil {
			return nil, e
		}
		result, e := r.s.db.ExecContext(ctx, `DELETE FROM eighti.agent_sessions WHERE session_ref=$1 AND tenant=$2 AND subject=$3`, ref, p.Organization, p.Subject)
		if e != nil {
			return nil, e
		}
		n, e := result.RowsAffected()
		if e != nil {
			return nil, e
		}
		return map[string]any{"agentRef": ref, "ended": n > 0}, nil
	}))
}
