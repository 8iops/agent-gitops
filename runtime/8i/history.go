package eighti

import (
	"context"
	"encoding/json"
	"net/http"
	"time"
)

type historyEntry struct {
	Event  string         `json:"event"`
	Task   string         `json:"task"`
	Thread string         `json:"thread"`
	Turn   string         `json:"turn"`
	Model  string         `json:"model"`
	Kind   string         `json:"kind"`
	At     time.Time      `json:"at"`
	Seq    int64          `json:"seq"`
	Part   int64          `json:"part"`
	Data   map[string]any `json:"data"`
}

func (r *Runtime) appendHistory(ctx context.Context, req *http.Request, p Principal) (any, error) {
	var input struct {
		Route  string         `json:"route"`
		Device *deviceReview  `json:"device"`
		Events []historyEntry `json:"events"`
	}
	if decode(req, &input) != nil {
		return nil, fail(400, "invalid_history")
	}
	if input.Device != nil && len(input.Events) == 0 {
		return r.offerDevice(ctx, p, input.Route, *input.Device)
	}
	if len(input.Events) == 0 || len(input.Events) > 100 {
		return nil, fail(400, "invalid_history")
	}
	for _, entry := range input.Events {
		switch entry.Kind {
		case "request", "commentary", "final_answer", "tool", "usage", "checkpoint", "task_started", "task_complete", "turn_aborted":
		default:
			return nil, fail(400, "invalid_kind")
		}
		if entry.Event == "" || entry.Task == "" || entry.At.IsZero() || entry.Data == nil || entry.Seq < 0 || entry.Part < 0 {
			return nil, fail(400, "invalid_event")
		}
		for k, v := range entry.Data {
			switch k {
			case "text", "id", "type", "status", "server", "tool", "exitCode", "duration_ms", "time_to_first_token_ms", "input_tokens", "cached_input_tokens", "output_tokens", "total_tokens", "task_result", "turn_status", "source_revision", "report_sha256", "patch_sha256", "publication", "fixed_checks", "image_digest", "served_models", "hasChanges", "missingRollout", "unreadable":
			default:
				return nil, fail(400, "invalid_field")
			}
			switch v.(type) {
			case float64, bool, string:
			default:
				return nil, fail(400, "invalid_value")
			}
		}
	}
	raw, err := json.Marshal(input.Events)
	if err != nil {
		return nil, err
	}
	var granted bool
	// Hash the canonical entry, including the source line, so retries are idempotent
	// and revised checkpoints remain independently addressable.
	err = r.s.db.QueryRowContext(ctx, `WITH owned AS (
 SELECT tenant,route_ref FROM eighti.inbox_routes WHERE tenant=$1 AND route_ref=$2
 AND recipient=$3 AND route_kind='agent' AND expires_at>now()
 ), written AS (
 INSERT INTO eighti.hive_events(tenant,route_ref,event_key,occurred_at,entry)
 SELECT tenant,route_ref,encode(sha256(convert_to(e::text,'UTF8')),'hex'),(e->>'at')::timestamptz,e
 FROM owned CROSS JOIN jsonb_array_elements($4::jsonb) e ON CONFLICT DO NOTHING
 ) SELECT EXISTS(SELECT FROM owned)`, p.Organization, input.Route, p.Subject, string(raw)).Scan(&granted)
	if err != nil {
		return nil, err
	}
	if !granted {
		return nil, fail(403, "route_denied")
	}
	return map[string]bool{"accepted": true}, nil
}

// gradeWork attaches the result of an independent check to a finished work order. Only
// the person who sent the order can grade it, and appendHistory refuses this kind, so an
// agent can never grade itself. Grades are append-only and the newest one counts.
func (r *Runtime) gradeWork(ctx context.Context, req *http.Request, p Principal) (any, error) {
	var in struct {
		Message string   `json:"messageRef"`
		Passed  *float64 `json:"passed"`
		Failed  *float64 `json:"failed"`
	}
	if decode(req, &in) != nil || !inboxText(in.Message, 128) || in.Passed == nil || in.Failed == nil ||
		!integral(in.Passed, 0, 10000) || !integral(in.Failed, 0, 10000) || *in.Passed+*in.Failed == 0 {
		return nil, fail(400, "invalid_grade")
	}
	res, err := r.s.db.ExecContext(ctx, `WITH work AS (
 SELECT m.tenant,m.route_ref,clock_timestamp() AS at,'inbox-'||encode(sha256(convert_to(m.route_ref||'/'||m.message_ref,'UTF8')),'hex') AS event
 FROM eighti.inbox_messages m JOIN eighti.hive_turns t USING(message_ref)
 WHERE m.tenant=$1 AND m.sender=$2 AND m.message_ref=$3 AND t.state='completed' AND m.body LIKE 'WORK ORDER v1%'
 ), graded AS (
 SELECT tenant,route_ref,at,jsonb_build_object('event',event,'task','centurion-work','thread','','turn','','model','','kind','grade',
 'at',to_char(at AT TIME ZONE 'UTC','YYYY-MM-DD"T"HH24:MI:SS.US"Z"'),'seq',0,'part',0,'data',jsonb_build_object('passed',$4::int,'total',$5::int)) AS entry FROM work
 ) INSERT INTO eighti.hive_events(tenant,route_ref,event_key,occurred_at,entry)
 SELECT tenant,route_ref,encode(sha256(convert_to(entry::text,'UTF8')),'hex'),at,entry FROM graded`, p.Organization, p.Subject, in.Message, int(*in.Passed), int(*in.Passed+*in.Failed))
	if err != nil {
		return nil, err
	}
	if n, _ := res.RowsAffected(); n != 1 {
		return nil, fail(404, "work_unavailable")
	}
	return map[string]bool{"accepted": true}, nil
}

func (r *Runtime) readHistory(ctx context.Context, req *http.Request, p Principal) (any, error) {
	var in struct {
		Route  string     `json:"route"`
		Before *time.Time `json:"before"`
		Key    string     `json:"key"`
	}
	if decode(req, &in) != nil || !inboxText(in.Route, 128) || (in.Before == nil) != (in.Key == "") {
		return nil, fail(400, "invalid_history_cursor")
	}
	var raw []byte
	var granted bool
	// The bridge derives inbox event IDs from route and message. Never trust an
	// agent-supplied sender. Even a workspace admin cannot read another inbox.
	err := r.s.db.QueryRowContext(ctx, `WITH permitted AS (
 SELECT r.tenant,r.route_ref FROM eighti.inbox_routes r JOIN eighti.inbox_grants g USING(tenant,route_ref)
 WHERE tenant=$1 AND route_ref=$2 AND g.sender=$3 AND r.route_kind='agent' AND least(r.expires_at,g.expires_at)>now()
 ), mine AS (
 SELECT m.*, 'inbox-'||encode(sha256(convert_to(m.route_ref||'/'||m.message_ref,'UTF8')),'hex') AS event
 FROM permitted JOIN eighti.inbox_messages m USING(tenant,route_ref) WHERE sender=$3
 ), timeline AS (
 SELECT h.occurred_at AS at,h.event_key AS key,h.entry AS item FROM permitted JOIN eighti.hive_events h USING(tenant,route_ref)
 WHERE h.entry->>'kind' NOT IN ('device_offer','device_approved') AND CASE WHEN h.entry->>'event' LIKE 'inbox-%' OR h.entry->>'task'='centurion-inbox'
 THEN EXISTS (SELECT FROM mine WHERE event=h.entry->>'event')
 ELSE $4::boolean END
 UNION ALL
 SELECT m.created_at,'msg:'||m.message_ref,jsonb_build_object('kind','message','event',m.event,'task','centurion-inbox','at',m.created_at,
 'data',jsonb_build_object('text',m.body,'state',coalesce(t.state,'queued'),'reply',t.reply,'ackedAt',m.acked_at,'messageRef',m.message_ref,'threadRef',m.thread_ref))
 FROM mine m LEFT JOIN eighti.hive_turns t USING(message_ref)
 ), page AS (
 SELECT * FROM timeline WHERE $5::timestamptz IS NULL OR (at,key)<($5::timestamptz,$6::text)
 ORDER BY at DESC,key DESC LIMIT 51
 ), visible AS (SELECT * FROM page ORDER BY at DESC,key DESC LIMIT 50)
 SELECT EXISTS(SELECT FROM permitted),jsonb_build_object('events',coalesce((SELECT jsonb_agg(item ORDER BY at DESC,key DESC) FROM visible),'[]'),
 'next',CASE WHEN (SELECT count(*) FROM page)>50 THEN (SELECT jsonb_build_object('before',at,'key',key) FROM visible ORDER BY at,key LIMIT 1) END)`,
		p.Organization, in.Route, p.Subject, p.Role == "admin", in.Before, in.Key).Scan(&granted, &raw)
	if err != nil {
		return nil, err
	}
	if !granted {
		return nil, fail(403, "history_denied")
	}
	return json.RawMessage(raw), nil
}
