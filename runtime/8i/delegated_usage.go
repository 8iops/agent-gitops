package eighti

import (
	"context"
	"database/sql"
	"errors"
	"time"
)

type delegatedRead struct {
	claims            directoryClaims
	service, revision string
}

func authenticateRead(ctx context.Context, auth Authenticator, raw string) (Principal, *delegatedRead, error) {
	var d delegatedRead
	var p Principal
	var err error
	switch a := auth.(type) {
	case directoryAuthority:
		d.service = "8iops/agent-runtime.v1"
		p, err = a.verifyInto(raw, a.Binding, "tool://8iops/agent-directory", "agents.read", &d.claims)
	case catalogReadAuthority:
		d.service = "8iops/tool-catalog.v1"
		p, err = a.verifyInto(raw, a.CatalogBinding, "tool://8iops/tool-catalog", "catalog.read", &d.claims)
	default:
		p, err = auth.Authenticate(ctx, raw)
		return p, nil, err
	}
	return p, &d, err
}

const liveReadGrant = `SELECT min(revision_ref) AS revision_ref FROM eighti.active_read_grants
 WHERE tenant=$1 AND owner_org=$2 AND binding_ref=$3 AND tool_ref=$4 AND audience=$5 AND scope=$6 HAVING count(*)=1 AND min(revision_ref)<>''`

func (d *delegatedRead) check(ctx context.Context, r *Runtime) error {
	c := d.claims
	err := r.s.db.QueryRowContext(ctx, liveReadGrant, c.Tenant, c.Owner, c.Binding, c.Tool, c.Audience[0], c.Scopes[0]).Scan(&d.revision)
	if errors.Is(err, sql.ErrNoRows) {
		return fail(403, "delegated_read_denied")
	}
	if err != nil {
		return fail(503, "delegated_read_unavailable")
	}
	return nil
}

// Recheck the live revision and consume the verified delegation once in the same
// transaction as the successful outcome. No native user read is billed here.
func (d *delegatedRead) complete(ctx context.Context, r *Runtime, id, outcome string) error {
	c := d.claims
	if !c.Expiry.Time().After(time.Now()) {
		return denyDirectory
	}
	tx, err := r.s.db.BeginTx(ctx, nil)
	if err != nil {
		return err
	}
	defer tx.Rollback()
	res, err := tx.ExecContext(ctx, `INSERT INTO eighti.delegated_read_usage
 (operation_id,issuer,request_id,tenant,owner_org,binding_ref,revision_ref,service_ref)
 SELECT $7,$8,$9,$1,$2,$3,revision_ref,$10 FROM (`+liveReadGrant+`) g
 WHERE revision_ref=$11 ON CONFLICT DO NOTHING`,
		c.Tenant, c.Owner, c.Binding, c.Tool, c.Audience[0], c.Scopes[0], id, c.Issuer, c.ID, d.service, d.revision)
	if err != nil {
		return err
	}
	if n, err := res.RowsAffected(); err != nil || n != 1 {
		return denyDirectory
	}
	res, err = tx.ExecContext(ctx, `UPDATE eighti.operations SET state='Completed',status=200,response=$1::jsonb,finished_at=now()
 WHERE operation_id=$2 AND tenant=$3 AND subject=$4 AND state='Pending'`, outcome, id, c.Tenant, c.Subject)
	if err != nil {
		return err
	}
	if n, err := res.RowsAffected(); err != nil || n != 1 {
		return denyDirectory
	}
	return tx.Commit()
}
