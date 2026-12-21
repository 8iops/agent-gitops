package eighti

import (
	"context"
	"database/sql"
	"math"
	"net/http"
	"regexp"
	"strconv"
	"time"
)

// Activity events are an append-only RSI ledger. The agent reference is
// derived from the authenticated principal, never accepted from the caller.
// occurredAt is the caller's claim (backfill allowed); recorded_at is server time.
type activityEvent struct {
	EventID          string    `json:"eventId"`
	Harness          string    `json:"harness"`
	Kind             string    `json:"kind"`
	ToolName         *string   `json:"toolName"`
	ActivityCategory string    `json:"activityCategory"`
	Outcome          string    `json:"outcome"`
	ErrorClass       *string   `json:"errorClass"`
	LatencyMs        *float64  `json:"latencyMs"`
	AttemptSeq       *float64  `json:"attemptSeq"`
	WorkRef          *string   `json:"workRef"`
	OccurredAt       time.Time `json:"occurredAt"`
}

var (
	activityEventID  = regexp.MustCompile(`^aae_[a-f0-9]{32}$`)
	activityHarness  = regexp.MustCompile(`^[a-z0-9][a-z0-9._-]{0,63}$`)
	activityTool     = regexp.MustCompile(`^[A-Za-z0-9_.:-]{1,128}$`)
	activityError    = regexp.MustCompile(`^[a-z0-9][a-z0-9_.-]{0,63}$`)
	activityWorkRef  = regexp.MustCompile(`^(github:(pr|run):|agenttown:(run|task):|workorder:)[!-~]{1,240}$`)
	activityKinds    = map[string]bool{"tool_call": true, "task_start": true, "task_end": true, "handoff": true, "review": true, "error": true}
	activityOutcomes = map[string]bool{"ok": true, "error": true, "denied": true, "timeout": true, "cancelled": true}
)

func validActivity(e activityEvent, now time.Time) bool {
	ok := activityEventID.MatchString(e.EventID) && activityHarness.MatchString(e.Harness) && activityKinds[e.Kind] &&
		(activityCategories[e.ActivityCategory] || e.ActivityCategory == "none") && activityOutcomes[e.Outcome] &&
		!e.OccurredAt.IsZero()
	ok = ok && (e.ToolName == nil || activityTool.MatchString(*e.ToolName)) && (e.ErrorClass == nil || activityError.MatchString(*e.ErrorClass))
	ok = ok && (e.WorkRef == nil || activityWorkRef.MatchString(*e.WorkRef))
	ok = ok && integral(e.LatencyMs, 0, 86400000) && integral(e.AttemptSeq, 1, 1000000)
	return ok
}

func (r *Runtime) activityInstalled(ctx context.Context) error {
	var installed bool
	if e := r.s.db.QueryRowContext(ctx, "SELECT to_regclass('eighti.agent_activity_events') IS NOT NULL").Scan(&installed); e != nil {
		return e
	}
	if !installed {
		return fail(503, "activity_not_installed")
	}
	return nil
}

func (r *Runtime) activityRoutes(mux *http.ServeMux, auth Authenticator) {
	mux.Handle("POST /v1/activity/record", r.endpoint(auth, func(ctx context.Context, req *http.Request, p Principal) (any, error) {
		var in struct {
			SessionRef string          `json:"sessionRef"`
			Events     []activityEvent `json:"events"`
		}
		if e := decode(req, &in); e != nil {
			return nil, e
		}
		ref, e := presenceRef(p, in.SessionRef)
		if e != nil {
			return nil, e
		}
		now := time.Now()
		if len(in.Events) < 1 || len(in.Events) > 100 {
			return nil, fail(400, "invalid_activity")
		}
		for _, ev := range in.Events {
			if !validActivity(ev, now) {
				return nil, fail(400, "invalid_activity")
			}
		}
		if e = r.activityInstalled(ctx); e != nil {
			return nil, e
		}
		tx, e := r.s.db.BeginTx(ctx, nil)
		if e != nil {
			return nil, e
		}
		defer tx.Rollback()
		accepted := 0
		for _, ev := range in.Events {
			// Retried deliveries keep the first row; event ids are caller-generated nonces.
			res, e := tx.ExecContext(ctx, `INSERT INTO eighti.agent_activity_events(event_id,tenant,subject,agent_ref,harness,kind,tool_name,activity_category,outcome,error_class,latency_ms,attempt_seq,work_ref,occurred_at) VALUES($1,$2,$3,$4,$5,$6,$7,$8,$9,$10,$11,$12,$13,$14) ON CONFLICT(event_id) DO NOTHING`,
				ev.EventID, p.Organization, p.Subject, ref, ev.Harness, ev.Kind, ev.ToolName, ev.ActivityCategory, ev.Outcome, ev.ErrorClass, asInt(ev.LatencyMs), asInt(ev.AttemptSeq), ev.WorkRef, ev.OccurredAt.UTC())
			if e != nil {
				return nil, e
			}
			n, _ := res.RowsAffected()
			accepted += int(n)
		}
		if e = tx.Commit(); e != nil {
			return nil, e
		}
		return map[string]any{"agentRef": ref, "accepted": accepted, "duplicates": len(in.Events) - accepted}, nil
	}))
	mux.Handle("GET /v1/activity", r.endpoint(auth, func(ctx context.Context, req *http.Request, p Principal) (any, error) {
		limit := 200
		if v := req.URL.Query().Get("limit"); v != "" {
			n, e := strconv.Atoi(v)
			if e != nil || n < 1 || n > 1000 {
				return nil, fail(400, "invalid_limit")
			}
			limit = n
		}
		since := time.Now().Add(-24 * time.Hour)
		if v := req.URL.Query().Get("since"); v != "" {
			t, e := time.Parse(time.RFC3339, v)
			if e != nil {
				return nil, fail(400, "invalid_since")
			}
			since = t
		}
		var workRef *string
		if v := req.URL.Query().Get("workRef"); v != "" {
			if !activityWorkRef.MatchString(v) {
				return nil, fail(400, "invalid_work_reference")
			}
			workRef = &v
		}
		if e := r.activityInstalled(ctx); e != nil {
			return nil, e
		}
		// A registered Agent (e.g. a Centurion StatefulSet identity) is resolved from
		// the authenticated subject recorded at write time, never from caller input.
		named := "NULL::text"
		var installed bool
		if e := r.s.db.QueryRowContext(ctx, "SELECT to_regclass('eighti.meta_objects') IS NOT NULL").Scan(&installed); e != nil {
			return nil, e
		}
		if installed {
			named = `(SELECT m.ref FROM eighti.meta_objects m WHERE m.tenant=a.tenant AND m.subject=a.subject AND m.kind='agent' AND NOT m.revoked LIMIT 1)`
		}
		rows, e := r.s.db.QueryContext(ctx, `SELECT a.event_id,a.agent_ref,`+named+`,a.harness,a.kind,a.tool_name,a.activity_category,a.outcome,a.error_class,a.latency_ms,a.attempt_seq,a.work_ref,a.occurred_at FROM eighti.agent_activity_events a WHERE a.tenant=$1 AND a.occurred_at>=$2 AND ($3::text IS NULL OR a.work_ref=$3) ORDER BY a.occurred_at DESC, a.event_id LIMIT $4`, p.Organization, since, workRef, limit)
		if e != nil {
			return nil, e
		}
		defer rows.Close()
		out := []map[string]any{}
		for rows.Next() {
			var id, agent, harness, kind, cat, outcome string
			var tool, errClass, work, registered sql.NullString
			var latency, attempt sql.NullInt64
			var at time.Time
			if e = rows.Scan(&id, &agent, &registered, &harness, &kind, &tool, &cat, &outcome, &errClass, &latency, &attempt, &work, &at); e != nil {
				return nil, e
			}
			item := map[string]any{"eventId": id, "agentRef": agent, "harness": harness, "kind": kind, "activityCategory": cat, "outcome": outcome, "occurredAt": at}
			if registered.Valid {
				item["registeredAgentRef"] = registered.String
			}
			if tool.Valid {
				item["toolName"] = tool.String
			}
			if errClass.Valid {
				item["errorClass"] = errClass.String
			}
			if latency.Valid {
				item["latencyMs"] = latency.Int64
			}
			if attempt.Valid {
				item["attemptSeq"] = attempt.Int64
			}
			if work.Valid {
				item["workRef"] = work.String
			}
			out = append(out, item)
		}
		if e = rows.Err(); e != nil {
			return nil, e
		}
		return map[string]any{"organizationRef": p.Organization, "events": out}, nil
	}))
}

// JSON integers may arrive as 626.0; accept any integral value in range.
func integral(v *float64, lo, hi float64) bool {
	return v == nil || (*v == math.Trunc(*v) && *v >= lo && *v <= hi)
}
func asInt(v *float64) any {
	if v == nil {
		return nil
	}
	return int64(*v)
}
