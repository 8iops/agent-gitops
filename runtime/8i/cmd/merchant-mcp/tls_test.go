package main

import (
	"crypto"
	"crypto/x509"
	"encoding/pem"
	"net/http"
	"net/http/httptest"
	"os"
	"testing"
)

func TestProjectedTLS(t *testing.T) {
	dir := t.TempDir()
	cert, key := dir+"/tls.crt", dir+"/tls.key"
	if _, err := serverTLS(cert, key); err == nil {
		t.Fatal("accepted missing TLS projection")
	}
	sample := httptest.NewTLSServer(http.NotFoundHandler())
	defer sample.Close()
	pair := sample.TLS.Certificates[0]
	der, err := x509.MarshalPKCS8PrivateKey(pair.PrivateKey.(crypto.Signer))
	if err != nil {
		t.Fatal(err)
	}
	if err := os.WriteFile(cert, pem.EncodeToMemory(&pem.Block{Type: "CERTIFICATE", Bytes: pair.Certificate[0]}), 0600); err != nil {
		t.Fatal(err)
	}
	if _, err := serverTLS(cert, key); err == nil {
		t.Fatal("accepted partial TLS projection")
	}
	if err := os.WriteFile(key, pem.EncodeToMemory(&pem.Block{Type: "PRIVATE KEY", Bytes: der}), 0600); err != nil {
		t.Fatal(err)
	}
	cfg, err := serverTLS(cert, key)
	if err != nil {
		t.Fatal(err)
	}
	if err := os.Remove(key); err != nil {
		t.Fatal(err)
	}
	if _, err := cfg.GetCertificate(nil); err == nil {
		t.Fatal("served stale certificate")
	}
}
