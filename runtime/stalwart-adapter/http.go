package stalwart

import (
	"bytes"
	"context"
	"encoding/json"
	"io"
	"mime"
	"net/http"
)

// Resolve authenticates the incoming caller, authorizes the exact connection,
// and freshly resolves account/scopes/custody. It must never trust body identity.
type Resolve func(context.Context, *http.Request, string) (Principal, Access, error)
type Handler struct {
	Origin            string
	Resolve           Resolve
	Journal           Journal
	Management        func(context.Context, Principal, string) bool
	ManagementDomains func(context.Context, Principal, string) []string
}
type request struct {
	Email          string         `json:"email,omitempty"`
	DomainID       string         `json:"domainId,omitempty"`
	Name           string         `json:"name,omitempty"`
	Description    string         `json:"description,omitempty"`
	PlanHash       string         `json:"planHash,omitempty"`
	IdempotencyKey string         `json:"idempotencyKey,omitempty"`
	Response       string         `json:"response,omitempty"`
	Object         string         `json:"object,omitempty"`
	Patch          map[string]any `json:"patch,omitempty"`
	Mail           *Mail          `json:"mail,omitempty"`
	Connection     string         `json:"connectionRef"`
	Text           string         `json:"text,omitempty"`
	ID             string         `json:"id,omitempty"`
	Collection     string         `json:"collection,omitempty"`
	Position       int            `json:"position,omitempty"`
	Limit          int            `json:"limit,omitempty"`
	After          string         `json:"after,omitempty"`
	Before         string         `json:"before,omitempty"`
	TimeZone       string         `json:"timeZone,omitempty"`
	Href           string         `json:"href,omitempty"`
}

func (h Handler) ServeHTTP(w http.ResponseWriter, r *http.Request) {
	if r.Method != "POST" {
		w.Header().Set("Allow", "POST")
		writeJSON(w, 405, map[string]string{"error": "method_not_allowed"})
		return
	}
	schema, schemaErr := requestSchema(r.URL.Path)
	if schemaErr != nil {
		writeJSON(w, 503, map[string]string{"error": "schema_unavailable"})
		return
	}
	if schema == nil {
		writeJSON(w, 404, map[string]string{"error": "not_found"})
		return
	}
	contentType, _, err := mime.ParseMediaType(r.Header.Get("Content-Type"))
	if r.Header.Get("Content-Type") != "" && (err != nil || contentType != "application/json") {
		writeJSON(w, 415, map[string]string{"error": "json_required"})
		return
	}
	raw, readErr := io.ReadAll(io.LimitReader(r.Body, 1<<20+1))
	if readErr != nil || len(raw) > 1<<20 || validateBody(r.URL.Path, raw) != nil {
		writeJSON(w, 400, map[string]string{"error": "invalid_request"})
		return
	}
	if r.URL.RawQuery != "" {
		writeJSON(w, 400, map[string]string{"error": "unexpected_query"})
		return
	}
	var in request
	d := json.NewDecoder(bytes.NewReader(raw))
	d.DisallowUnknownFields()
	if d.Decode(&in) != nil || in.Connection == "" || d.Decode(new(any)) != io.EOF {
		writeJSON(w, 400, map[string]string{"error": "invalid_request"})
		return
	}
	if h.Resolve == nil {
		writeJSON(w, 503, map[string]string{"error": "credential_resolver_unavailable"})
		return
	}
	p, a, err := h.Resolve(r.Context(), r, in.Connection)
	if err != nil {
		writeJSON(w, 403, map[string]string{"error": "connection_denied"})
		return
	}
	c, err := New(p, a, h.Origin)
	if err != nil {
		writeJSON(w, 403, map[string]string{"error": "binding_invalid"})
		return
	}
	var out any
	switch r.URL.Path {
	case "/v1/mail/send/plan":
		if in.Mail == nil {
			writeJSON(w, 400, map[string]string{"error": "mail_required"})
			return
		}
		out, err = c.MailPlan(r.Context(), h.Journal, in.Connection, *in.Mail)
	case "/v1/mail/send/apply":
		out, err = c.MailApply(r.Context(), h.Journal, in.Connection, in.PlanHash, in.IdempotencyKey)
	case "/v1/contacts/write/plan":
		out, err = c.projectionPlan(r.Context(), h.Journal, "contacts.write", in)
	case "/v1/contacts/write/apply":
		out, err = c.projectionApply(r.Context(), h.Journal, "contacts.write", in)
	case "/v1/calendar/subscribe/plan":
		out, err = c.projectionPlan(r.Context(), h.Journal, "calendar.subscribe", in)
	case "/v1/calendar/subscribe/apply":
		out, err = c.projectionApply(r.Context(), h.Journal, "calendar.subscribe", in)
	case "/v1/calendar/respond/plan":
		out, err = c.CalendarPlan(r.Context(), h.Journal, in.Connection, in.ID, in.Response)
	case "/v1/calendar/respond/apply":
		out, err = c.CalendarApply(r.Context(), h.Journal, in.Connection, in.PlanHash, in.IdempotencyKey)
	case "/v1/admin/accounts/query", "/v1/admin/read", "/v1/admin/update/plan", "/v1/admin/update/apply", "/v1/admin/provision/plan", "/v1/admin/provision/apply":
		admin := Admin{Data: c, ManagementScope: h.Management != nil && h.Management(r.Context(), p, in.Connection)}
		if h.ManagementDomains != nil {
			admin.AllowedDomains = h.ManagementDomains(r.Context(), p, in.Connection)
		}
		switch r.URL.Path {
		case "/v1/admin/accounts/query":
			out, err = admin.Accounts(r.Context(), in.DomainID, in.Position, in.Limit)
		case "/v1/admin/provision/plan":
			out, err = admin.ProvisionPlan(r.Context(), h.Journal, in.Connection, in.DomainID, in.Name, in.Description)
		case "/v1/admin/provision/apply":
			out, err = admin.ProvisionApply(r.Context(), h.Journal, in.Connection, in.PlanHash, in.IdempotencyKey)
		case "/v1/admin/read":
			out, err = admin.Read(r.Context(), in.Object, in.ID)
		case "/v1/admin/update/plan":
			out, err = admin.Plan(r.Context(), h.Journal, in.Connection, in.Object, in.ID, in.Patch)
		default:
			out, err = admin.Apply(r.Context(), h.Journal, in.Connection, in.PlanHash, in.IdempotencyKey)
		}

	case "/v1/mail/query":
		out, err = c.MailQuery(r.Context(), in.Text, in.Collection, in.Position, in.Limit)
	case "/v1/mail/read":
		out, err = c.MailRead(r.Context(), in.ID)
	case "/v1/mail/mailboxes":
		out, err = c.Mailboxes(r.Context())
	case "/v1/calendar/query":
		out, err = c.CalendarQuery(r.Context(), in.After, in.Before, in.TimeZone, in.Position, in.Limit)
	case "/v1/calendar/read":
		out, err = c.CalendarRead(r.Context(), in.ID, in.TimeZone)
	case "/v1/calendar/calendars":
		out, err = c.Calendars(r.Context())
	case "/v1/contacts/query":
		out, err = c.ContactQuery(r.Context(), in.Text, in.Collection, in.Position, in.Limit)
	case "/v1/contacts/read":
		out, err = c.ContactRead(r.Context(), in.ID)
	case "/v1/contacts/addressbooks":
		out, err = c.AddressBooks(r.Context())
	case "/v1/files/list":
		out, err = c.FilesList(r.Context(), in.Href)
	case "/v1/files/read":
		out, err = c.FilesRead(r.Context(), in.Href)
	default:

		writeJSON(w, 404, map[string]string{"error": "not_found"})
		return
	}
	if err != nil {
		status, code := operationError(err)
		writeJSON(w, status, map[string]string{"error": code})
		return
	}
	writeJSON(w, 200, out)
}
