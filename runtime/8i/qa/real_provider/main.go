//go:build providerqa

// Local acceptance launcher: production services and OIDC, with an explicit
// process-local test CA. This is not built into the product image entrypoint.
package main

import (
	"context"
	"crypto/tls"
	"crypto/x509"
	"encoding/json"
	eighti "github.com/8iops/agent-gitops/runtime/8i"
	"log"
	"net/http"
	"os"
	"time"
)

func main() {
	raw, e := os.ReadFile(os.Getenv("EIGHTI_ACCEPTANCE_CA_FILE"))
	if e != nil {
		log.Fatal("acceptance CA missing")
	}
	roots := x509.NewCertPool()
	if !roots.AppendCertsFromPEM(raw) {
		log.Fatal("acceptance CA invalid")
	}
	transport := http.DefaultTransport.(*http.Transport).Clone()
	transport.TLSClientConfig = &tls.Config{MinVersion: tls.VersionTLS12, RootCAs: roots}
	http.DefaultTransport = transport
	ctx := context.Background()
	r, e := eighti.Open(ctx, os.Getenv("EIGHTI_DATABASE_URL"))
	if e != nil {
		log.Fatal("acceptance DB unavailable")
	}
	defer r.Close()
	raw, e = os.ReadFile(os.Getenv("EIGHTI_STALWART_CREDENTIAL_FILES"))
	if e != nil {
		log.Fatal("custody map missing")
	}
	var files map[string]string
	if json.Unmarshal(raw, &files) != nil {
		log.Fatal("custody map invalid")
	}
	if e = r.ConfigureStalwart(eighti.StalwartConfig{Origin: os.Getenv("EIGHTI_STALWART_ORIGIN"), CredentialFiles: files}); e != nil {
		log.Fatal("provider configuration invalid")
	}
	auth, e := eighti.NewOIDC(ctx, os.Getenv("EIGHTI_OIDC_ISSUER"), os.Getenv("EIGHTI_OIDC_AUDIENCE"), os.Getenv("EIGHTI_ORGANIZATION_RESOLVER"))
	if e != nil {
		log.Fatal("acceptance OIDC unavailable")
	}
	log.Fatal((&http.Server{Addr: os.Getenv("EIGHTI_LISTEN"), Handler: r.Handler(auth), ReadHeaderTimeout: 5 * time.Second}).ListenAndServe())
}
