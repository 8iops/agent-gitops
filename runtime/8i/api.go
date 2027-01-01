package eighti

import (
	"context"
	"crypto/rand"
	"encoding/hex"
	"encoding/json"
	"errors"
	"io"
	"net/http"
	"strings"
	"time"
	"unicode/utf8"

	"github.com/8iops/agent-gitops/runtime/8i/internal/portrait"
)

type APIError struct {
	Code    string `json:"code"`
	Message string `json:"message"`
}
type Response struct {
	OperationID string    `json:"operationId"`
	Result      any       `json:"result,omitempty"`
	Error       *APIError `json:"error,omitempty"`
}
type failure struct {
	status int
	code   string
}

func (e failure) Error() string          { return e.code }
func fail(status int, code string) error { return failure{status, code} }
func randomID(prefix string) string {
	var b [16]byte
	if _, e := rand.Read(b[:]); e != nil {
		panic(e)
	}
	return prefix + hex.EncodeToString(b[:])
}
func decode(req *http.Request, v any) error {
	d := json.NewDecoder(io.LimitReader(req.Body, (1<<20)+1))
	d.DisallowUnknownFields()
	if d.Decode(v) != nil {
		return fail(400, "invalid_request")
	}
	var rest any
	if d.Decode(&rest) != io.EOF {
		return fail(400, "invalid_request")
	}
	return nil
}
func (r *Runtime) endpoint(auth Authenticator, handler func(context.Context, *http.Request, Principal) (any, error)) http.Handler {
	return http.HandlerFunc(func(w http.ResponseWriter, req *http.Request) {
		id := randomID("op_")
		w.Header().Set("Cache-Control", "no-store")
		w.Header().Set("X-Operation-ID", id)
		finish := func(status int, result any, e error) {
			w.Header().Set("Content-Type", "application/json")
			w.WriteHeader(status)
			response := Response{OperationID: id, Result: result}
			if e != nil {
				response.Result = nil
				response.Error = &APIError{Code: e.Error(), Message: e.Error()}
			}
			json.NewEncoder(w).Encode(response)
		}
		h := req.Header.Get("Authorization")
		if auth == nil || !strings.HasPrefix(h, "Bearer ") || len(h) > 16384 {
			finish(401, nil, errors.New("identity_required"))
			return
		}
		p, usage, e := authenticateRead(req.Context(), auth, strings.TrimPrefix(h, "Bearer "))
		if e != nil || !validPrincipal(p) {
			finish(401, nil, errors.New("identity_denied"))
			return
		}
		if usage != nil {
			if selected := req.Header.Values("X-RE8CH-Tenant"); len(selected) > 1 || len(selected) == 1 && selected[0] != p.Organization {
				finish(403, nil, errors.New("active_organization_mismatch"))
				return
			}
		}
		_, e = r.s.db.ExecContext(req.Context(), `INSERT INTO eighti.operations(operation_id,tenant,subject,method,path,state) VALUES($1,$2,$3,$4,$5,'Pending')`, id, p.Organization, p.Subject, req.Method, req.URL.Path)
		if e != nil {
			finish(503, nil, errors.New("operation_store_unavailable"))
			return
		}
		var result any
		if usage != nil {
			e = usage.check(req.Context(), r)
		}
		if e == nil {
			result, e = handler(req.Context(), req, p)
		}
		status := 200
		code := ""
		state := "Completed"
		if e != nil {
			status = 500
			state = "Unknown"
			code = "operation_failed"
			var f failure
			if errors.As(e, &f) {
				status = f.status
				code = f.code
				if status >= 500 {
					state = "Unknown"
				} else {
					state = "Rejected"
				}
			}
			e = errors.New(code)
		}
		storedResult := result
		if strings.HasPrefix(req.URL.Path, "/internal/hive/") || req.URL.Path == "/v1/hive/context" || req.URL.Path == "/v1/catalog/invoke" || strings.HasPrefix(req.URL.Path, "/v1/inbox/") {
			storedResult = map[string]any{"outputRetained": false}
		}
		outcome, _ := json.Marshal(Response{OperationID: id, Result: storedResult, Error: func() *APIError {
			if e != nil {
				return &APIError{code, code}
			}
			return nil
		}()})
		persist, cancel := context.WithTimeout(context.WithoutCancel(req.Context()), 3*time.Second)
		defer cancel()
		if e == nil && usage != nil {
			if err := usage.complete(persist, r, id, string(outcome)); err == nil {
				finish(status, result, nil)
				return
			} else {
				status, state, result, e = 503, "Unknown", nil, errors.New("delegated_read_unavailable")
				if errors.Is(err, denyDirectory) {
					status, state, e = 403, "Rejected", errors.New("delegated_read_denied")
				}
				outcome, _ = json.Marshal(Response{OperationID: id, Error: &APIError{Code: e.Error(), Message: e.Error()}})
			}
		}
		_, writeErr := r.s.db.ExecContext(persist, `UPDATE eighti.operations SET state=$1,status=$2,response=$3::jsonb,finished_at=now() WHERE operation_id=$4`, state, status, string(outcome), id)
		if writeErr != nil {
			finish(503, nil, errors.New("operation_outcome_unknown"))
			return
		}
		finish(status, result, e)
	})
}
func validPrincipal(p Principal) bool {
	return p.Subject != "" && tenantName.MatchString(p.Organization) && (p.Role == "viewer" || p.Role == "operator" || p.Role == "admin")
}
func (r *Runtime) routes(mux *http.ServeMux, auth Authenticator) {
	mux.Handle("GET /docs/", docsHandler())
	mux.Handle("POST /internal/hive/devices", r.endpoint(auth, r.reviewDevices))
	mux.Handle("POST /internal/hive/append", r.endpoint(auth, r.appendHistory))
	mux.Handle("POST /internal/hive/history", r.endpoint(auth, r.readHistory))
	r.connectionRoutes(mux, auth)
	r.mountHarness(mux, auth)
	r.presenceRoutes(mux, auth)
	r.inboxRoutes(mux, auth)
	mux.Handle("GET /v1/hive/context", r.endpoint(auth, r.hiveContext))
	mux.Handle("POST /v1/hive/report", r.endpoint(auth, r.hiveReport))
	mux.Handle("POST /v1/hive/usage", r.endpoint(auth, r.usageReport))
	mux.Handle("POST /v1/hive/grade", r.endpoint(auth, r.gradeWork))
	r.activityRoutes(mux, auth)
	r.publicAgentRoutes(mux)
	r.nodeRoutes(mux, auth)
	mux.Handle("POST /v1/meta/operations", r.endpoint(r.metaAuthenticator(auth), r.metaOperation))
	r.catalogLifecycleRoutes(mux, auth)
	mux.Handle("GET /v1/skills", r.endpoint(auth, func(ctx context.Context, req *http.Request, p Principal) (any, error) {
		v, e := r.s.search(request{Tenant: p.Organization, Subject: p.Subject, Query: req.URL.Query().Get("query")})
		if e != nil {
			return nil, fail(400, "invalid_search")
		}
		return v, nil
	}))
	mux.Handle("POST /v1/skills", r.endpoint(auth, func(ctx context.Context, req *http.Request, p Principal) (any, error) {
		if p.Role == "viewer" {
			return nil, fail(403, "operator_required")
		}
		var in submitInput
		if e := decode(req, &in); e != nil {
			return nil, e
		}
		v, e := r.s.submit(request{Tenant: p.Organization, Subject: p.Subject, Name: in.Name, Description: in.Description, Workflow: in.Workflow, Visibility: in.Visibility}, false)
		if e != nil {
			return nil, fail(400, "draft_rejected")
		}
		return v, nil
	}))
	mux.Handle("POST /v1/skills/load", r.endpoint(auth, func(ctx context.Context, req *http.Request, p Principal) (any, error) {
		var in loadInput
		if e := decode(req, &in); e != nil {
			return nil, e
		}
		v, e := r.s.load(request{Tenant: p.Organization, Subject: p.Subject, SkillRef: in.SkillRef, Instruction: in.Instruction})
		if e != nil {
			return nil, fail(404, "workflow_unavailable")
		}
		return v, nil
	}))
	mux.Handle("POST /v1/workflows/review", r.endpoint(auth, r.reviewWorkflow))
	mux.Handle("GET /v1/agents", r.endpoint(auth, func(ctx context.Context, req *http.Request, p Principal) (any, error) {
		return r.agents(directoryContext(ctx, auth, req.Header.Get("Authorization")), p)
	}))
	mux.Handle("POST /v1/sessions", r.endpoint(auth, func(ctx context.Context, req *http.Request, p Principal) (any, error) {
		var in describeInput
		if e := decode(req, &in); e != nil {
			return nil, e
		}
		ref := randomID("agent_")
		return r.describe(ctx, p, ref, in)
	}))
	mux.Handle("POST /v1/sessions/{sessionRef}/describe", r.endpoint(auth, func(ctx context.Context, req *http.Request, p Principal) (any, error) {
		var owner bool
		e := r.s.db.QueryRowContext(ctx, `SELECT EXISTS(SELECT FROM eighti.agent_sessions WHERE session_ref=$1 AND tenant=$2 AND subject=$3 AND expires_at>now())`, req.PathValue("sessionRef"), p.Organization, p.Subject).Scan(&owner)
		if e != nil {
			return nil, e
		}
		if !owner {
			return nil, fail(404, "session_unavailable")
		}
		var in describeInput
		if e = decode(req, &in); e != nil {
			return nil, e
		}
		return r.describe(ctx, p, req.PathValue("sessionRef"), in)
	}))
	mux.Handle("DELETE /v1/sessions/{sessionRef}", r.endpoint(auth, func(ctx context.Context, req *http.Request, p Principal) (any, error) {
		result, e := r.s.db.ExecContext(ctx, `DELETE FROM eighti.agent_sessions WHERE session_ref=$1 AND tenant=$2 AND subject=$3`, req.PathValue("sessionRef"), p.Organization, p.Subject)
		if e != nil {
			return nil, e
		}
		n, _ := result.RowsAffected()
		if n == 0 {
			return nil, fail(404, "session_unavailable")
		}
		return map[string]any{"sessionRef": req.PathValue("sessionRef"), "ended": true}, nil
	}))
	mux.Handle("GET /v1/catalog", r.endpoint(auth, r.readCatalog))
	mux.Handle("GET /v1/operations/{operationId}", r.endpoint(auth, func(ctx context.Context, req *http.Request, p Principal) (any, error) {
		var state string
		var response json.RawMessage
		var status *int
		e := r.s.db.QueryRowContext(ctx, `SELECT state,status,response FROM eighti.operations WHERE operation_id=$1 AND tenant=$2 AND subject=$3`, req.PathValue("operationId"), p.Organization, p.Subject).Scan(&state, &status, &response)
		if e != nil {
			return nil, fail(404, "operation_unavailable")
		}
		return map[string]any{"operationId": req.PathValue("operationId"), "state": state, "httpStatus": status, "response": response}, nil
	}))
	mux.Handle("POST /v1/catalog/invoke", r.endpoint(auth, r.invokeCatalog))
	mux.HandleFunc("GET /api/openapi.json", func(w http.ResponseWriter, _ *http.Request) {
		w.Header().Set("Content-Type", "application/json")
		w.Write(OpenAPI)
	})
}
func (r *Runtime) reviewWorkflow(ctx context.Context, req *http.Request, p Principal) (any, error) {
	if p.Role != "admin" {
		return nil, fail(403, "reviewer_required")
	}
	var in struct {
		SkillRef string `json:"skillRef"`
		Publish  bool   `json:"publish"`
	}
	if e := decode(req, &in); e != nil {
		return nil, e
	}
	tx, e := r.s.db.BeginTx(ctx, nil)
	if e != nil {
		return nil, e
	}
	defer tx.Rollback()
	var org, author string
	e = tx.QueryRowContext(ctx, `SELECT tenant,subject FROM eighti.dynamic_skills WHERE ref=$1 AND status='Pending' FOR UPDATE`, in.SkillRef).Scan(&org, &author)
	if e != nil || org != p.Organization || author == p.Subject {
		return nil, fail(403, "independent_reviewer_required")
	}
	status := "Revoked"
	if in.Publish {
		status = "Published"
		_, e = tx.ExecContext(ctx, `UPDATE eighti.dynamic_skills SET status='Revoked',reviewer=$1,reviewed_at=now()::text WHERE status='Published' AND (tenant,name,owner_subject)=(SELECT tenant,name,owner_subject FROM eighti.dynamic_skills WHERE ref=$2)`, p.Subject, in.SkillRef)
	}
	if e == nil {
		_, e = tx.ExecContext(ctx, `UPDATE eighti.dynamic_skills SET status=$1,reviewer=$2,reviewed_at=now()::text WHERE ref=$3`, status, p.Subject, in.SkillRef)
	}
	if e == nil {
		e = tx.Commit()
	}
	if e != nil {
		return nil, fail(409, "review_conflict")
	}
	return map[string]any{"skillRef": in.SkillRef, "status": status}, nil
}
func (r *Runtime) agents(ctx context.Context, p Principal) (any, error) {
	// A registration changes the public label, never the session heartbeat or expiry.
	query := `SELECT session_ref,display_name,activity_category,heartbeat_at,reported_state,status_started_at,expires_at FROM eighti.agent_sessions WHERE tenant=$1 AND expires_at>now() ORDER BY session_ref`
	var installed bool
	if err := r.s.db.QueryRowContext(ctx, "SELECT to_regclass('eighti.meta_objects') IS NOT NULL").Scan(&installed); err != nil {
		return nil, err
	}
	if installed {
		query = `SELECT a.session_ref,coalesce(m.definition->>'displayName',a.display_name),a.activity_category,a.heartbeat_at,a.reported_state,a.status_started_at,a.expires_at
   FROM eighti.agent_sessions a LEFT JOIN eighti.meta_objects m ON m.tenant=a.tenant AND m.subject=a.subject AND m.kind='agent' AND NOT m.revoked
   WHERE a.tenant=$1 AND a.expires_at>now() ORDER BY a.session_ref`
	}
	rows, e := r.s.db.QueryContext(ctx, query, p.Organization)
	if e != nil {
		return nil, e
	}
	defer rows.Close()
	out := []map[string]any{}
	for rows.Next() {
		var ref, name, cat, state string
		var at, started, expires time.Time
		if e = rows.Scan(&ref, &name, &cat, &at, &state, &started, &expires); e != nil {
			return nil, e
		}
		out = append(out, map[string]any{"agentRef": ref, "displayName": name, "avatarUrl": portrait.URL(name), "activityCategory": cat, "heartbeatAt": at, "state": state, "statusStartedAt": started, "expiresAt": expires})
	}
	if err := rows.Err(); err != nil {
		return nil, err
	}
	result := directoryResult(ctx, p.Organization, out)
	if r.public != nil && r.public.Organization == p.Organization {
		if err := r.centurionDirectory(ctx, result); err != nil {
			return nil, err
		}
	}
	return result, nil
}
func (r *Runtime) describe(ctx context.Context, p Principal, ref string, in describeInput) (any, error) {
	if strings.ContainsRune(in.DisplayName, 0) || len(strings.TrimSpace(in.DisplayName)) < 1 || utf8.RuneCountInString(in.DisplayName) > 120 || !activityCategories[in.ActivityCategory] {
		return nil, fail(400, "invalid_description")
	}
	_, e := r.s.db.ExecContext(ctx, `INSERT INTO eighti.agent_sessions(session_ref,tenant,subject,display_name,activity_category,expires_at) VALUES($1,$2,$3,$4,$5,now()+interval '2 minutes') ON CONFLICT(session_ref) DO UPDATE SET display_name=excluded.display_name,activity_category=excluded.activity_category,heartbeat_at=now(),expires_at=excluded.expires_at`, ref, p.Organization, p.Subject, in.DisplayName, in.ActivityCategory)
	return map[string]any{"published": e == nil, "agentRef": ref}, e
}

func (r *Runtime) readCatalog(ctx context.Context, _ *http.Request, p Principal) (any, error) {
	items, e := r.Catalog(ctx, p.Organization)
	if e != nil {
		return nil, fail(503, "catalog_unavailable")
	}
	return map[string]any{"organizationRef": p.Organization, "items": items}, nil
}
