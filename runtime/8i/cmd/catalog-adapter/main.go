package main

import (
	"context"
	"database/sql"
	"log"
	"net/http"
	"os"
	"time"

	eighti "github.com/8iops/agent-gitops/runtime/8i"
	"github.com/8iops/agent-gitops/runtime/8i/catalogadapter"
	_ "github.com/jackc/pgx/v5/stdlib"
)

func main() {
	if os.Getenv("CATALOG_DATABASE_URL") == "" {
		log.Fatal("catalog database projection required")
	}
	db, err := sql.Open("pgx", os.Getenv("CATALOG_DATABASE_URL"))
	if err != nil {
		log.Fatal("catalog connection configuration invalid")
	}
	defer db.Close()
	db.SetMaxOpenConns(4)
	db.SetMaxIdleConns(2)
	db.SetConnMaxLifetime(5 * time.Minute)
	ctx, cancel := context.WithTimeout(context.Background(), 15*time.Second)
	defer cancel()
	if db.PingContext(ctx) != nil {
		log.Fatal("catalog authority unavailable")
	}
	auth, err := eighti.NewOIDC(ctx, os.Getenv("CATALOG_OIDC_ISSUER"), os.Getenv("CATALOG_OIDC_AUDIENCE"), os.Getenv("CATALOG_ORGANIZATION_RESOLVER"))
	if err != nil {
		log.Fatal("catalog identity authority unavailable")
	}
	addr := os.Getenv("CATALOG_LISTEN")
	if addr == "" {
		addr = ":8080"
	}
	server := &http.Server{Addr: addr, Handler: catalogadapter.Handler(catalogadapter.Reader{DB: db}, auth), ReadHeaderTimeout: 5 * time.Second, IdleTimeout: 60 * time.Second}
	if err = server.ListenAndServe(); err != nil && err != http.ErrServerClosed {
		log.Fatal("catalog adapter stopped")
	}
}
