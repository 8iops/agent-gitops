package eighti

import (
	"bytes"
	"context"
	"encoding/json"
	"errors"
	stalwart "github.com/8iops/agent-gitops/runtime/stalwart-adapter"
	"net/http"
	"net/url"
	"strings"
	"time"
)

type StalwartConfig struct {
	Origin          string
	CredentialFiles map[string]string
}
type providerAccess struct {
	Connection        string          `json:"connectionRef"`
	Access            stalwart.Access `json:"access"`
	Management        bool            `json:"management"`
	ManagementDomains []string        `json:"managementDomains"`
}

func (r *Runtime) ConfigureStalwart(config StalwartConfig) error {
	u, e := url.Parse(config.Origin)
	if e != nil || u.Scheme != "https" || u.Host == "" || u.User != nil || u.Fragment != "" || u.RawQuery != "" || (u.Path != "" && u.Path != "/") {
		return errors.New("customer Stalwart HTTPS origin required")
	}
	for ref, path := range config.CredentialFiles {
		if !credentialReference.MatchString(ref) || path == "" {
			return errors.New("invalid custody reference mapping")
		}
	}
	r.stalwart = &config
	return nil
}

type stalwartJournal struct{ journal *MutationJournal }

func (j stalwartJournal) Save(ctx context.Context, p stalwart.Plan) error {
	return j.journal.Save(ctx, MutationPlan{Hash: p.Hash, Tenant: p.Tenant, Subject: p.Subject, Connection: p.Connection, Account: p.Account, Operation: p.Operation, Arguments: p.Arguments, ExpiresAt: p.ExpiresAt})
}
func (j stalwartJournal) Claim(ctx context.Context, hash, key, tenant, subject string) (stalwart.Plan, error) {
	p, e := j.journal.Claim(ctx, hash, key, tenant, subject)
	return stalwart.Plan{Hash: p.Hash, Tenant: p.Tenant, Subject: p.Subject, Connection: p.Connection, Account: p.Account, Operation: p.Operation, Arguments: p.Arguments, ExpiresAt: p.ExpiresAt}, e
}
func (j stalwartJournal) Finish(ctx context.Context, hash, state string, out map[string]any) error {
	return j.journal.Finish(ctx, hash, state, out)
}

var stalwartPaths = []string{"/v1/mail/query", "/v1/mail/read", "/v1/mail/mailboxes", "/v1/mail/send/plan", "/v1/mail/send/apply", "/v1/calendar/query", "/v1/calendar/read", "/v1/calendar/calendars", "/v1/contacts/write/plan", "/v1/contacts/write/apply", "/v1/calendar/subscribe/plan", "/v1/calendar/subscribe/apply", "/v1/calendar/respond/plan", "/v1/calendar/respond/apply", "/v1/contacts/query", "/v1/contacts/read", "/v1/contacts/addressbooks", "/v1/files/list", "/v1/files/read", "/v1/admin/accounts/query", "/v1/admin/read", "/v1/admin/update/plan", "/v1/admin/update/apply", "/v1/admin/provision/plan", "/v1/admin/provision/apply"}

func (r *Runtime) stalwartRoutes(mux *http.ServeMux, auth Authenticator) {
	mux.HandleFunc("GET /api/stalwart/openapi.json", func(w http.ResponseWriter, _ *http.Request) {
		w.Header().Set("Content-Type", "application/json")
		w.Write(StalwartOpenAPI)
	})
	for _, path := range stalwartPaths {
		mux.Handle("POST "+path, r.componentEndpoint(auth))
	}
}
func (r *Runtime) componentEndpoint(auth Authenticator) http.Handler {
	return http.HandlerFunc(func(w http.ResponseWriter, req *http.Request) {
		id := randomID("op_")
		w.Header().Set("X-Operation-ID", id)
		w.Header().Set("Cache-Control", "no-store")
		h := req.Header.Get("Authorization")
		if auth == nil || !strings.HasPrefix(h, "Bearer ") || len(h) > 16384 {
			componentError(w, 401, id, "identity_required")
			return
		}
		p, e := auth.Authenticate(req.Context(), strings.TrimPrefix(h, "Bearer "))
		if e != nil || !validPrincipal(p) {
			componentError(w, 401, id, "identity_denied")
			return
		}
		r.serveStalwart(w, req, p, id)
	})
}

// REST and MCP share binding resolution, authorization, operation receipts and journal.
func (r *Runtime) serveStalwart(w http.ResponseWriter, req *http.Request, p Principal, id string) {
	if r.stalwart == nil {
		componentError(w, 503, id, "component_not_configured")
		return
	}
	_, e := r.s.db.ExecContext(req.Context(), `INSERT INTO eighti.operations(operation_id,tenant,subject,method,path,state) VALUES($1,$2,$3,$4,$5,'Pending')`, id, p.Organization, p.Subject, req.Method, req.URL.Path)
	if e != nil {
		componentError(w, 503, id, "operation_store_unavailable")
		return
	}
	var resolved providerAccess
	handler := stalwart.Handler{Origin: r.stalwart.Origin, Journal: stalwartJournal{r.MutationJournal()}, Resolve: func(ctx context.Context, incoming *http.Request, connection string) (stalwart.Principal, stalwart.Access, error) {
		var err error
		resolved, err = r.resolveBinding(ctx, p, connection)
		if err != nil {
			return stalwart.Principal{}, stalwart.Access{}, err
		}
		return stalwart.Principal{Tenant: p.Organization, Subject: p.Subject}, resolved.Access, nil
	}, Management: func(context.Context, stalwart.Principal, string) bool {
		return p.Role == "admin" && resolved.Management
	}, ManagementDomains: func(context.Context, stalwart.Principal, string) []string {
		if p.Role == "admin" && resolved.Management {
			return resolved.ManagementDomains
		}
		return nil
	}}
	recorder := &componentResponse{header: make(http.Header), Code: 200}
	handler.ServeHTTP(recorder, req)
	var output any
	invalidOutput := recorder.Code < 400 && json.Unmarshal(recorder.Body.Bytes(), &output) != nil
	if recorder.overflow || invalidOutput {
		recorder.Code = 502
	}
	var problem struct {
		Error string `json:"error"`
	}
	_ = json.Unmarshal(recorder.Body.Bytes(), &problem)
	state := "Completed"
	if recorder.Code >= 400 {
		state = "Rejected"
		if recorder.Code >= 500 || problem.Error == "operation_unconfirmed" || problem.Error == "rotation_unknown" || problem.Error == "revocation_unknown" {
			state = "Unknown"
		}
	}
	ctx, cancel := context.WithTimeout(context.WithoutCancel(req.Context()), 3*time.Second)
	defer cancel()
	_, e = r.s.db.ExecContext(ctx, `UPDATE eighti.operations SET state=$1,status=$2,response='{"outputRetained":false}'::jsonb,finished_at=now() WHERE operation_id=$3`, state, recorder.Code, id)
	if e != nil {
		componentError(w, 503, id, "operation_outcome_unknown")
		return
	}
	if recorder.overflow {
		componentError(w, 502, id, "provider_response_too_large")
		return
	}
	if recorder.Code >= 400 {

		allowed := map[string]bool{"plan_stale": true, "operation_unconfirmed": true, "rotation_unknown": true, "revocation_unknown": true, "invalid_request": true, "connection_denied": true, "binding_invalid": true, "provider_operation_failed": true, "not_found": true, "invalid_arguments": true, "permission_denied": true, "not_permitted": true, "conflict": true, "not_supported": true}
		if !allowed[problem.Error] {
			problem.Error = "component_request_rejected"
		}
		componentError(w, recorder.Code, id, problem.Error)
		return
	}
	if invalidOutput {
		componentError(w, 502, id, "provider_response_invalid")
		return
	}
	for _, secret := range []string{resolved.Access.Bearer, resolved.Access.Password} {
		if secret != "" {
			output = redactCredential(output, secret)
		}
	}
	JSONStatus(w, recorder.Code, output)
}
func JSONStatus(w http.ResponseWriter, status int, value any) {
	w.Header().Set("Content-Type", "application/json")
	w.WriteHeader(status)
	json.NewEncoder(w).Encode(value)
}

type componentResponse struct {
	header   http.Header
	Code     int
	Body     bytes.Buffer
	overflow bool
}

func (w *componentResponse) Header() http.Header    { return w.header }
func (w *componentResponse) WriteHeader(status int) { w.Code = status }
func (w *componentResponse) Write(raw []byte) (int, error) {
	if w.Body.Len()+len(raw) > 8<<20 {
		w.overflow = true
		return 0, errors.New("response limit")
	}
	return w.Body.Write(raw)
}

func componentError(w http.ResponseWriter, status int, id, code string) {
	JSONStatus(w, status, Response{OperationID: id, Error: &APIError{Code: code, Message: code}})
}
