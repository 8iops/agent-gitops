package eighti

import (
	"context"
	"crypto/sha256"
	"encoding/hex"
	"encoding/json"
	"net/http"
	"regexp"
	"strings"
	"time"
	"unicode/utf8"
)

// ManagedEvent is the AgentTown pump wire format. No identity or target
// supplied by a caller selects the execution principal or the sandbox.
type ManagedEvent struct {
	Action   string          `json:"action"`
	Channel  string          `json:"channelRef"`
	Task     string          `json:"taskRef"`
	Revision int64           `json:"claimRevision"`
	Envelope ManagedEnvelope `json:"envelope"`
}

type ManagedEnvelope struct {
	ID         string `json:"event_id"`
	Repository string `json:"source_repository"`
	Commit     string `json:"source_revision"`
	URL        string `json:"source_url"`
	Title      string `json:"task_title"`
	Context    string `json:"task_context"`
	Task       string `json:"task_ref"`
}

// ManagedTarget is compared across the active grant, live provider inventory
// and original claim. Replacing a sandbox never transfers outstanding work.
type ManagedTarget struct {
	Tenant, Agent, Subject, RuntimeUID, Sandbox string
	Generation                                  int64
}

type ManagedAuthority struct {
	Grant, Live, Claim                                            ManagedTarget
	Channel, WorkerSubject, ClaimedBy, SourceUpdatedAt            string
	AuthorizationID, SessionID                                    string
	ClaimRevision                                                 int64
	Envelope                                                      ManagedEnvelope
	LeaseUntil, GrantUntil, SessionUntil, ModelUntil, BudgetUntil time.Time
}

// Resolve must reject missing, ambiguous, revoked or inactive records and
// return an independent, verified queue envelope. Execute must conditionally
// check the same snapshot and deadline at admission, deduplicate by target
// and event ID, and return only the verified pump receipt. Reads cannot submit.
type ManagedBackend interface {
	Resolve(ctx context.Context, tenant, channel, task string) (ManagedAuthority, error)
	Execute(ctx context.Context, authority ManagedAuthority, action string, deadline time.Time) (json.RawMessage, error)
}

var managedSHA = regexp.MustCompile("^[0-9a-f]{40}$")
var managedRepo = regexp.MustCompile("^[A-Za-z0-9][A-Za-z0-9-]{0,38}/[A-Za-z0-9_.-]{1,100}$")
var managedIssue = regexp.MustCompile("^/issues/[1-9][0-9]*(#issuecomment-[1-9][0-9]*)?$")

func (a ManagedAuthority) admit(p Principal, in ManagedEvent, now time.Time) (time.Time, bool) {
	t := a.Grant
	deny := time.Time{}
	if !validPrincipal(p) || p.Role == "viewer" || p.Organization != t.Tenant || p.Subject != a.WorkerSubject ||
		t != a.Live || t != a.Claim || t.Agent == "" || t.Subject == "" || t.RuntimeUID == "" || t.Sandbox == "" || t.Generation <= 0 ||
		a.ClaimedBy != t.Agent || a.AuthorizationID == "" || a.SessionID == "" || a.SourceUpdatedAt == "" ||
		a.Channel != t.Agent || a.Channel != in.Channel || a.ClaimRevision != in.Revision || a.Envelope != in.Envelope || in.Task != a.Envelope.Task {
		return deny, false
	}
	e := a.Envelope
	digest := sha256.Sum256([]byte(strings.Join([]string{t.Agent, in.Task, a.SourceUpdatedAt}, "\x1f")))
	path, ok := strings.CutPrefix(e.URL, "https://github.com/"+e.Repository)
	if !ok || !managedIssue.MatchString(path) || !managedRepo.MatchString(e.Repository) || strings.HasSuffix(e.Repository, "/.") || strings.HasSuffix(e.Repository, "/..") ||
		!managedSHA.MatchString(e.Commit) || e.ID != "codex-"+hex.EncodeToString(digest[:20]) || len(e.Context) > 30000 || utf8.RuneCountInString(e.Title) > 240 {
		return deny, false
	}
	limit := a.LeaseUntil
	if limit.After(now.Add(16 * time.Minute)) {
		return deny, false
	}
	for _, until := range []time.Time{a.SessionUntil, a.GrantUntil} {
		if until.Before(limit) {
			limit = until
		}
	}
	switch in.Action {
	case "submit":
		for _, until := range []time.Time{a.ModelUntil, a.BudgetUntil} {
			if until.Before(limit) {
				limit = until
			}
		}
	case "status", "result": // An expired inference budget does not erase a receipt.
	default:
		return deny, false
	}
	return limit, limit.After(now)
}

// ManagedEventHandler is for an independent, authenticated worker listener.
// Bind only after installing a customer backend with verified provider access.
func ManagedEventHandler(auth Authenticator, b ManagedBackend) http.Handler {
	mux := http.NewServeMux()
	mux.HandleFunc("POST /internal/managed-agent-event", func(w http.ResponseWriter, r *http.Request) {
		w.Header().Set("Cache-Control", "no-store")
		token, ok := strings.CutPrefix(r.Header.Get("Authorization"), "Bearer ")
		if auth == nil || !ok || token == "" || len(token) > 16384 || len(r.Header.Values("Authorization")) != 1 {
			w.WriteHeader(401)
			return
		}
		p, err := auth.Authenticate(r.Context(), token)
		if err != nil || !validPrincipal(p) || p.Role == "viewer" {
			w.WriteHeader(403)
			return
		}
		r.Body = http.MaxBytesReader(w, r.Body, 48000)
		var in ManagedEvent
		if decode(r, &in) != nil || !tenantName.MatchString(in.Channel) || in.Task == "" || len(in.Task) > 256 || strings.ContainsAny(in.Task, "\x00\x1f\r\n") || in.Revision <= 0 {
			w.WriteHeader(400)
			return
		}
		if b == nil {
			w.WriteHeader(503)
			return
		}
		a, err := b.Resolve(r.Context(), p.Organization, in.Channel, in.Task)
		if err != nil {
			w.WriteHeader(403)
			return
		}
		deadline, allowed := a.admit(p, in, time.Now())
		if !allowed {
			w.WriteHeader(403)
			return
		}
		ctx, cancel := context.WithDeadline(r.Context(), deadline)
		defer cancel()
		out, err := b.Execute(ctx, a, in.Action, deadline)
		if err != nil || len(out) > 2<<20 || !json.Valid(out) {
			w.WriteHeader(503)
			return
		}
		w.Header().Set("Content-Type", "application/json")
		w.Write(out)
	})
	return mux
}
