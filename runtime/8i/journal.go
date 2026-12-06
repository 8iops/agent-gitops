package eighti

import (
	"context"
	"encoding/json"
	"errors"
	"time"
)

// MutationPlan is a provider-neutral durable journal value. Adapter-specific Plan
// types are converted explicitly at the integration boundary. Arguments can be
// private business content and are never copied into HTTP operation receipts.
type MutationPlan struct {
	Hash       string         `json:"hash"`
	Tenant     string         `json:"tenant"`
	Subject    string         `json:"subject"`
	Connection string         `json:"connection"`
	Account    string         `json:"account"`
	Operation  string         `json:"operation"`
	Arguments  map[string]any `json:"arguments"`
	ExpiresAt  time.Time      `json:"expiresAt"`
}
type MutationJournal struct{ runtime *Runtime }

func (r *Runtime) MutationJournal() *MutationJournal { return &MutationJournal{r} }
func (j *MutationJournal) Save(ctx context.Context, plan MutationPlan) error {
	if len(plan.Hash) != 64 || plan.Tenant == "" || plan.Subject == "" || !plan.ExpiresAt.After(time.Now()) || plan.ExpiresAt.After(time.Now().Add(15*time.Minute)) {
		return errors.New("invalid mutation plan")
	}
	raw, e := json.Marshal(plan)
	if e != nil {
		return e
	}
	_, e = j.runtime.s.db.ExecContext(ctx, `INSERT INTO eighti.mutation_plans(hash,tenant,subject,expires_at,plan,state) VALUES($1,$2,$3,$4,$5::jsonb,'Planned') ON CONFLICT(hash) DO NOTHING`, plan.Hash, plan.Tenant, plan.Subject, plan.ExpiresAt, string(raw))
	if e != nil {
		return e
	}
	var same bool
	e = j.runtime.s.db.QueryRowContext(ctx, `SELECT plan=$1::jsonb FROM eighti.mutation_plans WHERE hash=$2`, string(raw), plan.Hash).Scan(&same)
	if e != nil || !same {
		return errors.New("mutation plan conflict")
	}
	return nil
}

// Claim commits unknown BEFORE returning authority. A timeout/restart never
// reissues that authority, even for the same key; callers inspect the receipt.
func (j *MutationJournal) Claim(ctx context.Context, hash, key, tenant, subject string) (MutationPlan, error) {
	if len(key) < 8 || len(key) > 128 {
		return MutationPlan{}, errors.New("invalid mutation idempotency key")
	}
	var raw []byte
	e := j.runtime.s.db.QueryRowContext(ctx, `UPDATE eighti.mutation_plans SET state='outcome_unknown',idempotency_key=$1,updated_at=now() WHERE hash=$2 AND tenant=$3 AND subject=$4 AND state='Planned' AND expires_at>now() RETURNING plan`, key, hash, tenant, subject).Scan(&raw)
	if e != nil {
		return MutationPlan{}, errors.New("mutation claim denied or previously consumed")
	}
	var plan MutationPlan
	e = json.Unmarshal(raw, &plan)
	return plan, e
}
func (j *MutationJournal) Finish(ctx context.Context, hash, state string, out map[string]any) error {
	if state != "draft_created" && state != "submitted" && state != "failed" && state != "verified" && state != "stale" && state != "rejected" && state != "readback_mismatch" && state != "outcome_unknown" {
		return errors.New("invalid mutation outcome")
	}
	raw, e := json.Marshal(out)
	if e != nil {
		return e
	}
	result, e := j.runtime.s.db.ExecContext(ctx, `UPDATE eighti.mutation_plans SET state=$1,result=coalesce(result,'{}'::jsonb)||$2::jsonb,updated_at=now() WHERE hash=$3 AND (state='outcome_unknown' OR (state='draft_created' AND $1 IN ('submitted','failed','rejected','outcome_unknown')))`, state, string(raw), hash)
	if e != nil {
		return e
	}
	n, _ := result.RowsAffected()
	if n != 1 {
		return errors.New("mutation outcome transition denied")
	}
	return nil
}
