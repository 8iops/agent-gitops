package eighti

import (
	"context"
	"database/sql"
	"net/http"
	"strings"
	"time"
	"unicode/utf8"
)

type inboxMessage struct {
	MessageRef string    `json:"messageRef"`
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
	mux.Handle("POST /v1/inbox/send", r.endpoint(auth, r.inboxSend))
	mux.Handle("POST /v1/inbox/list", r.endpoint(auth, r.inboxList))
	mux.Handle("POST /v1/inbox/ack", r.endpoint(auth, r.inboxAck))
}

func (r *Runtime) inboxSend(ctx context.Context, req *http.Request, p Principal) (any, error) {
	var in struct {
		RouteRef   string `json:"routeRef"`
		RequestKey string `json:"requestKey"`
		Body       string `json:"body"`
	}
	if err := decode(req, &in); err != nil {
		return nil, err
	}
	if !inboxText(in.RouteRef, 128) || !inboxText(in.RequestKey, 128) || !inboxText(in.Body, 8192) {
		return nil, fail(400, "invalid_message")
	}
	// Read committed gives the retry a fresh snapshot after a concurrent insert.
	tx, err := r.s.db.BeginTx(ctx, &sql.TxOptions{Isolation: sql.LevelReadCommitted})
	if err != nil {
		return nil, err
	}
	defer tx.Rollback()
	var recipient, thread string
	err = tx.QueryRowContext(ctx, `SELECT r.recipient,r.thread_ref FROM eighti.inbox_routes r
 JOIN eighti.inbox_grants g USING (tenant,route_ref)
 WHERE r.tenant=$1 AND r.route_ref=$2 AND g.sender=$3
 AND r.expires_at>now() AND g.expires_at>now()`, p.Organization, in.RouteRef, p.Subject).Scan(&recipient, &thread)
	if err == sql.ErrNoRows {
		return nil, fail(403, "route_denied")
	}
	if err != nil {
		return nil, err
	}
	_, err = tx.ExecContext(ctx, `INSERT INTO eighti.inbox_messages
 (message_ref,tenant,sender,request_key,route_ref,recipient,thread_ref,body)
 VALUES ($1,$2,$3,$4,$5,$6,$7,$8) ON CONFLICT (tenant,sender,request_key) DO NOTHING`,
		randomID("msg_"), p.Organization, p.Subject, in.RequestKey, in.RouteRef, recipient, thread, in.Body)
	if err != nil {
		return nil, err
	}
	var receipt inboxReceipt
	err = tx.QueryRowContext(ctx, `SELECT message_ref,acked_at FROM eighti.inbox_messages
 WHERE tenant=$1 AND sender=$2 AND request_key=$3 AND route_ref=$4 AND body=$5`,
		p.Organization, p.Subject, in.RequestKey, in.RouteRef, in.Body).Scan(&receipt.MessageRef, &receipt.AckedAt)
	if err == sql.ErrNoRows {
		return nil, fail(409, "request_key_reused")
	}
	if err != nil {
		return nil, err
	}
	return receipt, tx.Commit()
}

const activeInbox = `m.tenant=$1 AND m.recipient=$2 AND m.route_ref=$3
 AND EXISTS (SELECT 1 FROM eighti.inbox_routes r JOIN eighti.inbox_grants g USING (tenant,route_ref)
 WHERE r.tenant=m.tenant AND r.route_ref=m.route_ref AND g.sender=m.sender
 AND r.expires_at>now() AND g.expires_at>now())`

func (r *Runtime) inboxList(ctx context.Context, req *http.Request, p Principal) (any, error) {
	var in struct {
		RouteRef string `json:"routeRef"`
	}
	if err := decode(req, &in); err != nil {
		return nil, err
	}
	if !inboxText(in.RouteRef, 128) {
		return nil, fail(400, "invalid_route")
	}
	rows, err := r.s.db.QueryContext(ctx, `SELECT message_ref,sender,thread_ref,body,created_at
 FROM eighti.inbox_messages m WHERE `+activeInbox+` AND acked_at IS NULL
 ORDER BY created_at,message_ref LIMIT 50`, p.Organization, p.Subject, in.RouteRef)
	if err != nil {
		return nil, err
	}
	defer rows.Close()
	items := []inboxMessage{}
	for rows.Next() {
		var m inboxMessage
		if err := rows.Scan(&m.MessageRef, &m.Sender, &m.ThreadRef, &m.Body, &m.CreatedAt); err != nil {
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
 WHERE `+activeInbox+` AND message_ref=$4 RETURNING message_ref,acked_at`,
		p.Organization, p.Subject, in.RouteRef, in.MessageRef).Scan(&out.MessageRef, &out.AckedAt)
	if err == sql.ErrNoRows {
		return nil, fail(404, "message_unavailable")
	}
	return out, err
}
