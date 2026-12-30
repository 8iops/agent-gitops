package main

import (
	"context"
	"crypto/tls"
	"crypto/x509"
	"errors"
	"log"
	"net"
	"net/http"
	"os"
	"strings"
	"syscall"
	"time"

	"github.com/coder/websocket"
)

// This human-only console is deliberately absent from the MCP target registry.
const (
	pilotLabel    = "chrome:agent001"
	pilotAPI      = "https://kubernetes.default.svc/apis/subresources.kubevirt.io/v1/namespaces/re8ch-desktop/virtualmachineinstances/catalog-662f6c7993fb8e3fe5802b98/vnc?preserveSession=false"
	pilotMount    = "/run/merchant-vnc/"
	pilotProtocol = "plain.kubevirt.io"
)

func (p *portal) operatorTarget(label string) *workspace {
	if label == codexOwnerLabel {
		return p.codexOwner
	}
	if label == pilotLabel {
		return p.pilot
	}
	if saved := p.recovery[label]; saved != nil {
		return saved
	}
	return p.targets[label]
}

func (p *portal) enablePilot(dir string) error {
	pem, err := os.ReadFile(dir + "ca.crt")
	roots := x509.NewCertPool()
	if err != nil || !roots.AppendCertsFromPEM(pem) {
		return failed
	}
	w := &workspace{control: &control{},
		platform: "chrome", account: "agent001",
		consoleToken: dir + "token", host: pilotAPI,
		client: &http.Client{
			Timeout: 10 * time.Second, CheckRedirect: noRedirect,
			Transport: &http.Transport{
				TLSClientConfig:     &tls.Config{RootCAs: roots, MinVersion: tls.VersionTLS12},
				TLSHandshakeTimeout: 5 * time.Second, DisableCompression: true, MaxResponseHeaderBytes: 16384,
			},
		},
	}
	if _, err := w.consoleOptions(); err != nil {
		return err
	}
	p.pilot = w
	return nil
}

func (w *workspace) consoleOptions() (*websocket.DialOptions, error) {
	// Reopen the projected volume on each handshake so rotation takes effect.
	raw, err := os.ReadFile(w.consoleToken)
	token := strings.TrimSpace(string(raw))
	if err != nil || token == "" || len(token) > 16384 || strings.ContainsAny(token, " \t\r\n") {
		return nil, failed
	}
	return &websocket.DialOptions{
		HTTPClient:   w.client,
		HTTPHeader:   http.Header{"Authorization": {"Bearer " + token}},
		Subprotocols: []string{pilotProtocol},
	}, nil
}

// Error strings can include upstream response content, URLs or credentials.
// Only call with a literal stage. Never log response text or frame content.
func consoleFailure(stage string, response *http.Response, err error) {
	status := 0
	if response != nil {
		status = response.StatusCode
	}
	var dns *net.DNSError
	var cert *tls.CertificateVerificationError
	var netErr net.Error
	category := "local"
	switch {
	case status == http.StatusSwitchingProtocols:
		category = "upgrade"
	case status != 0:
		category = "http"
	case errors.As(err, &dns):
		category = "dns"
	case errors.As(err, &cert):
		category = "tls_certificate"
	case errors.Is(err, context.DeadlineExceeded) || errors.As(err, &netErr) && netErr.Timeout():
		category = "timeout"
	case errors.Is(err, syscall.ECONNREFUSED):
		category = "refused"
	case errors.Is(err, syscall.ECONNRESET):
		category = "reset"
	case err != nil:
		category = "transport"
	}
	log.Printf("merchant_vnc stage=%s category=%s status=%d", stage, category, status)
}
