package eighti

import (
	"context"
	"encoding/json"
	"fmt"
	"net/http"
	"strconv"
	"strings"
	"time"
)

type worldCommand struct {
	ID      string `json:"id"`
	Ref     string `json:"ref"`
	Action  string `json:"action"`
	Payload string `json:"payload"`
}

func (r *Runtime) worldLog(ctx context.Context, p Principal, ref, kind, trace string, detail any) error {
	raw, e := json.Marshal(detail)
	if e != nil {
		return e
	}
	_, e = r.s.db.ExecContext(ctx, `WITH guard AS MATERIALIZED (SELECT pg_advisory_xact_lock(hashtextextended($1||':'||$2,813)))
 INSERT INTO eighti.world_events(tenant,subject,ref,kind,trace,detail) SELECT $1,$2,$3,$4,$5,$6::jsonb FROM guard`, p.Organization, p.Subject, ref, kind, trace, string(raw))
	return e
}

func (r *Runtime) worldBatch(ctx context.Context, p Principal, after int64, trace string) ([]json.RawMessage, error) {
	rows, e := r.s.db.QueryContext(ctx, `SELECT json_build_object('cursor',seq::text,'ref',ref,'kind',kind,'trace',trace,'detail',detail,'at',happened)
 FROM eighti.world_events WHERE tenant=$1 AND subject=$2 AND seq>$3 AND ($4='' OR trace=$4)
 AND happened>now()-interval '24 hours' ORDER BY seq LIMIT 256`, p.Organization, p.Subject, after, trace)
	if e != nil {
		return nil, e
	}
	defer rows.Close()
	out := []json.RawMessage{}
	for rows.Next() {
		var raw []byte
		if e = rows.Scan(&raw); e != nil {
			return nil, e
		}
		out = append(out, raw)
	}
	return out, rows.Err()
}

func (r *Runtime) worldRoutes(m *http.ServeMux, auth Authenticator) {
	m.HandleFunc("GET /v1/world/public", func(w http.ResponseWriter, q *http.Request) {
		var n, users int
		if e := r.s.db.QueryRowContext(q.Context(), `SELECT count(*),count(DISTINCT subject) FROM eighti.agent_sessions WHERE expires_at>now() AND reported_state<>'offline'`).Scan(&n, &users); e != nil {
			w.WriteHeader(503)
			return
		}
		w.Header().Set("Content-Type", "application/json")
		w.Header().Set("Cache-Control", "public,max-age=30")
		json.NewEncoder(w).Encode(map[string]int{"onlineSessions": n, "onlineUsers": users})
	})
	m.Handle("GET /v1/world/snapshot", r.endpoint(auth, func(ctx context.Context, q *http.Request, p Principal) (any, error) {
		var cursor string
		if e := r.s.db.QueryRowContext(ctx, `SELECT coalesce(max(seq),0)::text FROM eighti.world_events WHERE tenant=$1 AND subject=$2`, p.Organization, p.Subject).Scan(&cursor); e != nil {
			return nil, e
		}
		a, e := r.agents(directoryContext(ctx, auth, q.Header.Get("Authorization")), p)
		if e != nil {
			return nil, e
		}
		result := a.(map[string]any)
		result["cursor"] = cursor
		rows, e := r.s.db.QueryContext(ctx, `SELECT session_ref FROM eighti.agent_sessions WHERE tenant=$1 AND subject=$2 AND expires_at>now()`, p.Organization, p.Subject)
		if e != nil {
			return nil, e
		}
		defer rows.Close()
		owned := []string{}
		for rows.Next() {
			var ref string
			if e = rows.Scan(&ref); e != nil {
				return nil, e
			}
			owned = append(owned, ref)
		}
		result["owned"] = owned
		result["control"] = p.Role != "viewer"
		return result, rows.Err()
	}))
	for _, path := range []string{"history", "traces/{trace}"} {
		m.Handle("GET /v1/world/"+path, r.endpoint(auth, func(ctx context.Context, q *http.Request, p Principal) (any, error) {
			after, _ := strconv.ParseInt(q.URL.Query().Get("after"), 10, 64)
			return r.worldBatch(ctx, p, after, q.PathValue("trace"))
		}))
	}
	m.HandleFunc("GET /v1/world/events", func(w http.ResponseWriter, q *http.Request) {
		h := q.Header.Get("Authorization")
		if auth == nil || !strings.HasPrefix(h, "Bearer ") || len(h) > 16384 {
			w.WriteHeader(401)
			return
		}
		ctx := q.Context()
		p, e := auth.Authenticate(ctx, h[7:])
		if e != nil || !validPrincipal(p) {
			w.WriteHeader(401)
			return
		}
		after, _ := strconv.ParseInt(q.URL.Query().Get("after"), 10, 64)
		f, ok := w.(http.Flusher)
		if !ok {
			w.WriteHeader(503)
			return
		}
		w.Header().Set("Content-Type", "text/event-stream")
		w.Header().Set("Cache-Control", "no-store")
		w.Header().Set("X-Accel-Buffering", "no")
		tick := time.NewTicker(200 * time.Millisecond)
		defer tick.Stop()
		end := time.Now().Add(25 * time.Second)
		for i := 0; time.Now().Before(end); i++ {
			rows, err := r.worldBatch(ctx, p, after, "")
			if err != nil {
				if i == 0 {
					w.WriteHeader(503)
				}
				return
			}
			for _, raw := range rows {
				var ev struct{ Cursor string }
				if json.Unmarshal(raw, &ev) != nil {
					return
				}
				after, _ = strconv.ParseInt(ev.Cursor, 10, 64)
				if _, err = fmt.Fprintf(w, "id: %d\ndata: %s\n\n", after, raw); err != nil {
					return
				}
			}
			if i%25 == 0 {
				fmt.Fprint(w, ": alive\n\n")
			}
			if i%25 == 0 || len(rows) > 0 {
				f.Flush()
			}
			if len(rows) == 256 {
				continue
			}
			select {
			case <-ctx.Done():
				return
			case <-tick.C:
			}
		}
	})
	m.Handle("POST /v1/world/commands", r.endpoint(auth, func(ctx context.Context, q *http.Request, p Principal) (any, error) {
		var c worldCommand
		if p.Role == "viewer" {
			return nil, fail(403, "operator_required")
		}
		if decode(q, &c) != nil || len(c.ID) != 36 || len(c.Payload) > 8192 {
			return nil, fail(400, "invalid_command")
		}
		switch c.Action {
		case "dispatch", "handoff":
			if strings.TrimSpace(c.Payload) == "" {
				return nil, fail(400, "payload_required")
			}
		case "pause", "resume", "cancel", "stop":
			if c.Payload != "" {
				return nil, fail(400, "unexpected_payload")
			}
		default:
			return nil, fail(400, "unknown_command")
		}
		var id string
		e := r.s.db.QueryRowContext(ctx, `INSERT INTO eighti.world_commands AS c(tenant,subject,ref,id,action,payload)
 SELECT tenant,subject,session_ref,$4::uuid,$5,$6 FROM eighti.agent_sessions WHERE tenant=$1 AND subject=$2 AND session_ref=$3 AND expires_at>now()
 AND EXISTS (SELECT FROM eighti.world_events WHERE tenant=$1 AND subject=$2 AND ref=$3 AND kind='ready' AND happened>now()-interval '24 hours')
 AND ($5<>'handoff' OR EXISTS (SELECT 1 FROM eighti.agent_sessions WHERE tenant=$1 AND subject=$2 AND session_ref=$6 AND session_ref<>$3 AND expires_at>now()))
 ON CONFLICT(tenant,subject,id) DO UPDATE SET id=c.id WHERE c.action=excluded.action AND c.payload=excluded.payload AND c.ref=excluded.ref RETURNING id`, p.Organization, p.Subject, c.Ref, c.ID, c.Action, c.Payload).Scan(&id)
		if e != nil {
			return nil, fail(409, "command_not_accepted")
		}
		return map[string]string{"id": id, "state": "queued"}, nil
	}))
}
