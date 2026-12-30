package eighti

import (
	"context"
	"encoding/json"
	"net/http"
	"regexp"
	"strings"
)

type hiveUpdate struct {
	Route   string   `json:"routeRef"`
	Message string   `json:"messageRef"`
	State   string   `json:"state"`
	Reply   string   `json:"reply"`
	Tools   []string `json:"tools"`
}

var hiveTool = regexp.MustCompile(`^[a-zA-Z0-9_.:-]{1,120}$`)

func (v hiveUpdate) valid() bool {
	if !inboxText(v.Route, 128) || len(v.Reply) > 32768 || len(v.Tools) > 32 {
		return false
	}
	for _, name := range v.Tools {
		if !hiveTool.MatchString(name) {
			return false
		}
	}
	if v.State == "idle" {
		return v.Message == "" && v.Reply == "" && len(v.Tools) == 0
	}
	return inboxText(v.Message, 128) && (v.State == "completed" && strings.TrimSpace(v.Reply) != "" ||
		(v.State == "working" || v.State == "deferred") && v.Reply == "")
}

func (r *Runtime) hiveReport(ctx context.Context, req *http.Request, p Principal) (any, error) {
	var in hiveUpdate
	if decode(req, &in) != nil || !in.valid() {
		return nil, fail(400, "invalid_hive_report")
	}
	tx, err := r.s.db.BeginTx(ctx, nil)
	if err != nil {
		return nil, err
	}
	defer tx.Rollback()
	res, err := tx.ExecContext(ctx, `INSERT INTO eighti.hive_presence(tenant,route_ref)
 SELECT tenant,route_ref FROM eighti.inbox_routes WHERE tenant=$1 AND recipient=$2 AND route_ref=$3 AND expires_at>now()
 ON CONFLICT(tenant,route_ref) DO UPDATE SET seen_at=now()`, p.Organization, p.Subject, in.Route)
	if err != nil {
		return nil, err
	}
	if n, _ := res.RowsAffected(); n != 1 {
		return nil, fail(403, "route_denied")
	}
	if in.State != "idle" {
		if in.Tools == nil {
			in.Tools = []string{}
		}
		tools, _ := json.Marshal(in.Tools)
		res, err = tx.ExecContext(ctx, `INSERT INTO eighti.hive_turns AS t(message_ref,state,reply,tools)
 SELECT m.message_ref,$5,$6,$7::jsonb FROM eighti.inbox_messages m WHERE `+activeInbox+`
 AND m.route_ref=$3 AND m.message_ref=$4 AND m.acked_at IS NULL
 ON CONFLICT(message_ref) DO UPDATE SET updated_at=now(), state=excluded.state,reply=excluded.reply,tools=excluded.tools
 WHERE t.state<>'completed' OR (excluded.state='completed' AND t.reply=excluded.reply AND t.tools=excluded.tools)`, p.Organization, p.Subject, in.Route, in.Message, in.State, in.Reply, string(tools))
		if err != nil {
			return nil, err
		}
		if n, _ := res.RowsAffected(); n != 1 {
			return nil, fail(409, "turn_unavailable")
		}
	}
	return map[string]bool{"accepted": true}, tx.Commit()
}

// Bind each conversation to its sender and a currently authorized route.
func (r *Runtime) hiveContext(ctx context.Context, req *http.Request, p Principal) (any, error) {
	var raw []byte
	err := r.s.db.QueryRowContext(ctx, `WITH routes AS (
 SELECT r.route_ref,r.agent_ref,r.recipient,r.label,h.seen_at,least(g.expires_at,r.expires_at) AS expiry
 FROM eighti.inbox_routes r JOIN eighti.inbox_grants g USING(tenant,route_ref)
 LEFT JOIN eighti.hive_presence h USING(tenant,route_ref)
 WHERE r.tenant=$1 AND g.sender=$2 AND r.expires_at>now() AND g.expires_at>now() AND r.route_kind='agent'
 ), recent AS (
 SELECT m.*,t.reply,t.tools,t.state,t.updated_at FROM routes r JOIN eighti.inbox_messages m USING(route_ref)
 LEFT JOIN eighti.hive_turns t USING(message_ref)
 WHERE m.tenant=$1 AND m.sender=$2 ORDER BY m.created_at DESC,m.message_ref DESC LIMIT 100), channels AS (
 SELECT DISTINCT src.agent_ref AS source,dst.agent_ref AS destination
 FROM recent m JOIN routes dst ON dst.route_ref=m.route_ref
 JOIN routes src ON src.recipient=m.sender
 WHERE src.route_ref='direct:'||src.agent_ref AND dst.route_ref='direct:'||dst.agent_ref
 AND src.agent_ref<>dst.agent_ref
 AND (SELECT count(*) FROM routes WHERE recipient=m.sender AND route_ref='direct:'||agent_ref)=1)
 SELECT jsonb_build_object('organizationRef',$1::text,
 'channels',coalesce((SELECT jsonb_agg(jsonb_build_object('from',source,'to',destination,'protocol','Mailbox')
 ORDER BY source,destination) FROM channels),'[]'),'routes',coalesce((SELECT jsonb_agg(jsonb_build_object(
 'routeRef',route_ref,'agentRef',agent_ref,'label',label,'seenAt',seen_at,'expiresAt',expiry) ORDER BY agent_ref) FROM routes),'[]'),
 'messages',coalesce((SELECT jsonb_agg(jsonb_build_object('routeRef',route_ref,'messageRef',message_ref,
 'body',body,'createdAt',created_at,'ackedAt',acked_at,'state',coalesce(state,CASE WHEN acked_at IS NULL THEN 'queued' ELSE 'received' END),
 'updatedAt',updated_at,'reply',reply,'tools',tools) ORDER BY created_at,message_ref) FROM recent),'[]'))`, p.Organization, p.Subject).Scan(&raw)
	if err != nil {
		return nil, err
	}
	if page, _ := ctx.Value(pageKey{}).(*pageScope); page != nil {
		var result map[string]json.RawMessage
		if err := json.Unmarshal(raw, &result); err != nil {
			return nil, err
		}
		result["deviceReview"], _ = json.Marshal(p.Organization == "re8ch" && p.Role == "admin")
		result["organizations"], _ = json.Marshal(page.organizations)
		return result, nil
	}
	return json.RawMessage(raw), nil
}
