package eighti

import (
	"context"
	"database/sql"
	"errors"
)

// WorldWorker is bound by the host to its authenticated session. Never expose
// the Principal as a client-supplied parameter.
type WorldWorker struct {
	runtime   *Runtime
	principal Principal
	ref       string
}

func (r *Runtime) BindWorldWorker(ctx context.Context, p Principal, ref string) (*WorldWorker, error) {
	if !validPrincipal(p) {
		return nil, errors.New("invalid principal")
	}
	w := &WorldWorker{r, p, ref}
	var ok bool
	err := r.s.db.QueryRowContext(ctx, `SELECT EXISTS(SELECT FROM eighti.agent_sessions WHERE tenant=$1 AND subject=$2 AND session_ref=$3 AND expires_at>now())`, p.Organization, p.Subject, ref).Scan(&ok)
	if err != nil || !ok {
		return nil, errors.New("session unavailable")
	}
	return w, w.Emit(ctx, "ready", ref, map[string]bool{"control": true})
}
func (w *WorldWorker) Emit(ctx context.Context, kind, trace string, metadata any) error {
	return w.runtime.worldLog(ctx, w.principal, w.ref, kind, trace, metadata)
}

// Run one command at most once. A crash after claiming leaves outcome unknown,
// never an automatic second dispatch.
func (w *WorldWorker) Step(ctx context.Context, apply func(id, action, payload string) error) error {
	p := w.principal
	db := w.runtime.s.db
	var c worldCommand
	err := db.QueryRowContext(ctx, `UPDATE eighti.world_commands SET receipt='unknown'
 WHERE tenant=$1 AND subject=$2 AND id=(SELECT id FROM eighti.world_commands WHERE tenant=$1 AND subject=$2 AND ref=$3 AND receipt IS NULL AND created>now()-interval '30 seconds'
 AND EXISTS(SELECT FROM eighti.agent_sessions WHERE tenant=$1 AND subject=$2 AND session_ref=$3 AND expires_at>now())
 ORDER BY created LIMIT 1 FOR UPDATE SKIP LOCKED) RETURNING id,action,payload`, p.Organization, p.Subject, w.ref).Scan(&c.ID, &c.Action, &c.Payload)
	if errors.Is(err, sql.ErrNoRows) {
		return nil
	}
	if err != nil {
		return err
	}
	state := "applied"
	if apply(c.ID, c.Action, c.Payload) != nil {
		state = "rejected"
	}
	_, err = db.ExecContext(ctx, `UPDATE eighti.world_commands SET receipt=$4,payload='' WHERE tenant=$1 AND subject=$2 AND id=$3`, p.Organization, p.Subject, c.ID, state)
	if err != nil {
		return err
	}
	return w.Emit(ctx, "receipt", c.ID, map[string]string{"action": c.Action, "state": state})
}
