package eighti

import (
	"context"
	"database/sql"
	_ "embed"
	"errors"
	"fmt"
	_ "github.com/jackc/pgx/v5/stdlib"
	"strings"
)

//go:embed migrations/001_product.sql
var Migration string

type database struct{ *sql.DB }
type transaction struct{ *sql.Tx }

func placeholders(q string) string {
	n := 0
	return replace(q, &n)
}
func replace(q string, n *int) string {
	var b strings.Builder
	for _, r := range q {
		if r == '?' {
			*n++
			fmt.Fprintf(&b, "$%d", *n)
		} else {
			b.WriteRune(r)
		}
	}
	return b.String()
}
func (d *database) Begin() (*transaction, error) { tx, e := d.DB.Begin(); return &transaction{tx}, e }
func (d *database) Query(q string, a ...any) (*sql.Rows, error) {
	return d.DB.Query(placeholders(q), a...)
}
func (d *database) QueryRow(q string, a ...any) *sql.Row { return d.DB.QueryRow(placeholders(q), a...) }
func (d *database) Exec(q string, a ...any) (sql.Result, error) {
	return d.DB.Exec(placeholders(q), a...)
}
func (t *transaction) QueryRow(q string, a ...any) *sql.Row {
	return t.Tx.QueryRow(placeholders(q), a...)
}
func (t *transaction) Exec(q string, a ...any) (sql.Result, error) {
	return t.Tx.Exec(placeholders(q), a...)
}

type server struct{ db *database }

func Open(ctx context.Context, dsn string) (*Runtime, error) {
	if dsn == "" {
		return nil, errors.New("8i PostgreSQL DSN required")
	}
	db, e := sql.Open("pgx", dsn)
	if e != nil {
		return nil, e
	}
	if e = db.PingContext(ctx); e != nil {
		db.Close()
		return nil, e
	}
	// Deployment runs the reviewed migration separately with its DDL identity.
	var ready bool
	e = db.QueryRowContext(ctx, "SELECT to_regclass('eighti.catalog_revisions') IS NOT NULL AND to_regclass('eighti.catalog_heads') IS NOT NULL AND to_regclass('eighti.catalog_audiences') IS NOT NULL AND to_regclass('eighti.dynamic_skills') IS NOT NULL AND to_regclass('eighti.agent_sessions') IS NOT NULL AND (SELECT count(*)=2 FROM pg_attribute WHERE attrelid=to_regclass('eighti.agent_sessions') AND attname IN ('reported_state','status_started_at') AND NOT attisdropped AND attnotnull)").Scan(&ready)
	if e != nil || !ready {
		db.Close()
		return nil, errors.New("8i product schema is not initialized")
	}
	r := &Runtime{s: &server{db: &database{db}}}
	// During a rolling upgrade the old schema must still accept deliveries.
	e = db.QueryRowContext(ctx, `SELECT
  count(*) FILTER (WHERE table_name='inbox_messages' AND column_name IN ('hive_protocol','hive_source'))=2,
  count(*) FILTER (WHERE table_name='node_tasks' AND column_name='hive_protocol')=1,
  count(*) FILTER (WHERE table_name='hive_presence' AND column_name='usage')=1
  FROM information_schema.columns WHERE table_schema='eighti'`).Scan(&r.inboxOrigin, &r.nodeOrigin, &r.usageColumn)
	if e == nil {
		e = db.QueryRowContext(ctx, `SELECT coalesce(has_function_privilege(to_regprocedure('eighti.renew_inbox(text,text)')::oid,'EXECUTE'),false)`).Scan(&r.inboxRenewal)
	}
	if e != nil {
		db.Close()
		return nil, e
	}
	return r, nil
}
func (r *Runtime) Close() error { return r.s.db.Close() }
