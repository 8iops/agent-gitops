package eighti

import (
	"context"
	"database/sql"
	"log"
	"net/http"
	"os"
	"strings"
	"time"
	"unicode/utf8"
)

type inboxMessage struct {
	RouteRef   string    `json:"routeRef"`
	MessageRef string    `json:"messageRef"`
	ReplyTo    *string   `json:"replyTo"`
	Sender     string    `json:"sender"`
	ThreadRef  string    `json:"threadRef"`
	Body       string    `json:"body"`
	CreatedAt  time.Time `json:"createdAt"`
}
type inboxReceipt struct {
	MessageRef string     `json:"messageRef"`
	AckedAt    *time.Time `json:"ackedAt"`
}

func inboxText(s string, max int) bool {
	return strings.TrimSpace(s) != "" && !strings.ContainsRune(s, 0) && utf8.RuneCountInString(s) <= max
}

func (r *Runtime) inboxRoutes(mux *http.ServeMux, auth Authenticator) {
	mux.Handle("GET /v1/inbox/routes", r.endpoint(auth, r.inboxDiscover))
	mux.Handle("POST /v1/inbox/receipt", r.endpoint(auth, r.inboxReceiptStatus))
	send := r.endpoint(auth, r.inboxSend)
	mux.Handle("POST /v1/inbox/send", send)
	if os.Getenv("EIGHTI_PUBLIC_ORIGIN") == "https://eighti.service.re8ch.com" {
		for _, name := range strings.Fields("aurora eclipse magnetar nebula pulsar quasar redshift solaris supernova zenith") {
			mux.HandleFunc("POST /"+name, func(w http.ResponseWriter, req *http.Request) {
				// Keep the canonical operation's audit redaction and usage checks.
				alias := req.Clone(req.Context())
				alias.URL.Path, alias.URL.RawPath = "/v1/inbox/send", ""
				alias.SetPathValue("centurion", "centurion-"+name)
				send.ServeHTTP(w, alias)
			})
		}
	}
	mux.Handle("POST /v1/inbox/list", r.endpoint(auth, r.inboxList))
	mux.Handle("POST /v1/inbox/ack", r.endpoint(auth, r.inboxAck))
}

func (r *Runtime) inboxSend(ctx context.Context, req *http.Request, p Principal) (any, error) {
	var in struct {
		RouteRef   string  `json:"routeRef"`
		ReplyTo    *string `json:"replyTo"`
		RequestKey string  `json:"requestKey"`
		Body       string  `json:"body"`
	}
	if err := decode(req, &in); err != nil {
		return nil, err
	}
	agent := req.PathValue("centurion")
	if agent != "" && (p.Organization != "re8ch" || in.RouteRef != "") {
		return nil, fail(403, "route_denied")
	}
	if (in.ReplyTo != nil && !inboxText(*in.ReplyTo, 128)) || (agent == "" && !inboxText(in.RouteRef, 128)) || !inboxText(in.RequestKey, 128) || !inboxText(in.Body, 8192) {
		return nil, fail(400, "invalid_message")
	}
	// Read committed gives the retry a fresh snapshot after a concurrent insert.
	tx, err := r.s.db.BeginTx(ctx, &sql.TxOptions{Isolation: sql.LevelReadCommitted})
	if err != nil {
		return nil, err
	}
	defer tx.Rollback()
	var recipient, thread string
	var source sql.NullString
	var direct bool
	err = tx.QueryRowContext(ctx, `SELECT min(r.route_ref), min(r.recipient), min(r.thread_ref),
 bool_and(r.route_kind='agent' AND r.route_ref='direct:'||r.agent_ref),
 (SELECT CASE WHEN count(*)=1 THEN min(agent_ref) END FROM eighti.inbox_routes
 WHERE tenant=$1 AND recipient=$3 AND route_kind='agent' AND route_ref='direct:'||agent_ref AND expires_at>now())
 FROM eighti.inbox_routes r
 JOIN eighti.inbox_grants g USING (tenant,route_ref)
 WHERE r.tenant=$1 AND g.sender=$3
 AND (($4='' AND r.route_ref=$2) OR ($4<>'' AND r.route_kind='agent' AND r.agent_ref=$4))
 AND r.expires_at>now() AND g.expires_at>now()
 HAVING count(*)=1`, p.Organization, in.RouteRef, p.Subject, agent).Scan(&in.RouteRef, &recipient, &thread, &direct, &source)
	if err == sql.ErrNoRows {
		return nil, fail(403, "route_denied")
	}
	if err != nil {
		return nil, err
	}
	// A reply requires an independently authorized reverse route to the original sender.
	if in.ReplyTo != nil {
		var ok bool
		err = tx.QueryRowContext(ctx, `SELECT EXISTS(SELECT 1 FROM eighti.inbox_messages m WHERE m.tenant=$1 AND m.recipient=$2 AND m.sender=$3 AND m.message_ref=$4)`, p.Organization, p.Subject, recipient, *in.ReplyTo).Scan(&ok)
		if err != nil {
			return nil, err
		}
		if !ok {
			return nil, fail(403, "reply_denied")
		}
	}
	args := []any{randomID("msg_"), p.Organization, p.Subject, in.RequestKey, in.RouteRef, recipient, thread, in.Body, in.ReplyTo}
	insert := `INSERT INTO eighti.inbox_messages
 (message_ref,tenant,sender,request_key,route_ref,recipient,thread_ref,body,reply_to)
 VALUES ($1,$2,$3,$4,$5,$6,$7,$8,$9)`
	protocol := "Mailbox"
	if fromPlugin(ctx) {
		protocol = "Plugin"
	} else if req.Header.Get("X-8i-Channel") == "A2A" && source.Valid && p.Subject != recipient && direct {
		protocol = "A2A"
	}
	if r.inboxOrigin {
		args = append(args, protocol, source)
		insert = `INSERT INTO eighti.inbox_messages
 (message_ref,tenant,sender,request_key,route_ref,recipient,thread_ref,body,reply_to,hive_protocol,hive_source)
 VALUES ($1,$2,$3,$4,$5,$6,$7,$8,$9,$10,$11)`
	}
	_, err = tx.ExecContext(ctx, insert+` ON CONFLICT (tenant,sender,request_key) DO NOTHING`, args...)
	if err != nil {
		return nil, err
	}
	var receipt inboxReceipt
	err = tx.QueryRowContext(ctx, `SELECT message_ref,acked_at FROM eighti.inbox_messages
 WHERE tenant=$1 AND sender=$2 AND request_key=$3 AND route_ref=$4 AND body=$5 AND reply_to IS NOT DISTINCT FROM $6`,
		p.Organization, p.Subject, in.RequestKey, in.RouteRef, in.Body, in.ReplyTo).Scan(&receipt.MessageRef, &receipt.AckedAt)
	if err == sql.ErrNoRows {
		return nil, fail(409, "request_key_reused")
	}
	if err != nil {
		return nil, err
	}
	err = tx.Commit()
	if err == nil && !r.inboxOrigin && receipt.MessageRef == args[0] {
		r.live.record(p, receipt.MessageRef, protocol, source.String)
	}
	return receipt, err
}

// renewInbox extends the caller's own live rows that the binding authority marked as
// renewing. The caller's membership was verified for this request. A failure must not
// block the request: the row is still valid and the next request tries again.
func (r *Runtime) renewInbox(ctx context.Context, p Principal) {
	if !r.inboxRenewal {
		return
	}
	if _, err := r.s.db.ExecContext(ctx, `SELECT eighti.renew_inbox($1,$2)`, p.Organization, p.Subject); err != nil {
		log.Printf("inbox renewal failed: %v", err)
	}
}

const activeInbox = `m.tenant=$1 AND m.recipient=$2
 AND EXISTS (SELECT 1 FROM eighti.inbox_routes r JOIN eighti.inbox_grants g USING (tenant,route_ref)
 WHERE r.tenant=m.tenant AND r.route_ref=m.route_ref AND g.sender=m.sender
 AND r.expires_at>now() AND g.expires_at>now())`

func (r *Runtime) inboxList(ctx context.Context, req *http.Request, p Principal) (any, error) {
	var in struct {
		RouteRef *string `json:"routeRef"`
	}
	if err := decode(req, &in); err != nil {
		return nil, err
	}
	if in.RouteRef != nil && !inboxText(*in.RouteRef, 128) {
		return nil, fail(400, "invalid_route")
	}
	rows, err := r.s.db.QueryContext(ctx, `SELECT route_ref,message_ref,sender,thread_ref,body,created_at,reply_to
 FROM eighti.inbox_messages m WHERE `+activeInbox+` AND ($3::text IS NULL OR m.route_ref=$3) AND acked_at IS NULL
 ORDER BY created_at,message_ref LIMIT 50`, p.Organization, p.Subject, in.RouteRef)
	if err != nil {
		return nil, err
	}
	defer rows.Close()
	items := []inboxMessage{}
	for rows.Next() {
		var m inboxMessage
		if err := rows.Scan(&m.RouteRef, &m.MessageRef, &m.Sender, &m.ThreadRef, &m.Body, &m.CreatedAt, &m.ReplyTo); err != nil {
			return nil, err
		}
		items = append(items, m)
	}
	return map[string]any{"messages": items}, rows.Err()
}

func (r *Runtime) inboxAck(ctx context.Context, req *http.Request, p Principal) (any, error) {
	var in struct {
		RouteRef   string `json:"routeRef"`
		MessageRef string `json:"messageRef"`
	}
	if err := decode(req, &in); err != nil {
		return nil, err
	}
	if !inboxText(in.RouteRef, 128) || !inboxText(in.MessageRef, 128) {
		return nil, fail(400, "invalid_receipt")
	}
	var out inboxReceipt
	err := r.s.db.QueryRowContext(ctx, `UPDATE eighti.inbox_messages m SET acked_at=coalesce(acked_at,now())
 WHERE `+activeInbox+` AND m.route_ref=$3 AND message_ref=$4 RETURNING message_ref,acked_at`,
		p.Organization, p.Subject, in.RouteRef, in.MessageRef).Scan(&out.MessageRef, &out.AckedAt)
	if err == sql.ErrNoRows {
		return nil, fail(404, "message_unavailable")
	}
	return out, err
}

type inboxRoute struct {
	RouteRef  string    `json:"routeRef"`
	AgentRef  string    `json:"agentRef"`
	Kind      string    `json:"kind"`
	Label     string    `json:"label"`
	ExpiresAt time.Time `json:"expiresAt"`
}

func (r *Runtime) inboxDiscover(ctx context.Context, req *http.Request, p Principal) (any, error) {
	after := req.URL.Query().Get("after")
	if after != "" && !inboxText(after, 128) {
		return nil, fail(400, "invalid_cursor")
	}
	r.renewInbox(ctx, p)
	rows, err := r.s.db.QueryContext(ctx, `SELECT route_ref,agent_ref,route_kind,label,least(r.expires_at,g.expires_at)
 FROM eighti.inbox_routes r JOIN eighti.inbox_grants g USING(tenant,route_ref)
 WHERE tenant=$1 AND sender=$2 AND r.expires_at>now() AND g.expires_at>now()
 AND route_ref>$3 ORDER BY route_ref LIMIT 100`, p.Organization, p.Subject, after)
	if err != nil {
		return nil, err
	}
	defer rows.Close()
	items := []inboxRoute{}
	for rows.Next() {
		var v inboxRoute
		if err := rows.Scan(&v.RouteRef, &v.AgentRef, &v.Kind, &v.Label, &v.ExpiresAt); err != nil {
			return nil, err
		}
		items = append(items, v)
	}
	return map[string]any{"routes": items}, rows.Err()
}

func (r *Runtime) inboxReceiptStatus(ctx context.Context, req *http.Request, p Principal) (any, error) {
	var in struct {
		MessageRef string `json:"messageRef"`
	}
	if err := decode(req, &in); err != nil {
		return nil, err
	}
	if !inboxText(in.MessageRef, 128) {
		return nil, fail(400, "invalid_receipt")
	}
	var receipt inboxReceipt
	err := r.s.db.QueryRowContext(ctx, `SELECT message_ref,acked_at FROM eighti.inbox_messages
 WHERE tenant=$1 AND sender=$2 AND message_ref=$3`, p.Organization, p.Subject, in.MessageRef).Scan(&receipt.MessageRef, &receipt.AckedAt)
	if err == sql.ErrNoRows {
		return nil, fail(404, "message_unavailable")
	}
	return receipt, err
}
