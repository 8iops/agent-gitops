package main

import (
	"crypto/tls"
	"crypto/x509"
	"net/http"
	"os"
	"strings"
	"time"

	"github.com/coder/websocket"
)

// This human-only console is deliberately absent from the MCP target registry.
const (
	pilotLabel    = "chrome:agent001"
	pilotAPI      = "https://kubernetes.default.svc/apis/subresources.kubevirt.io/v1/namespaces/re8ch-desktop/virtualmachineinstances/catalog-662f6c7993fb8e3fe5802b98/vnc"
	pilotMount    = "/run/merchant-vnc/"
	pilotProtocol = "plain.kubevirt.io"
)

func (p *portal) operatorTarget(label string) *workspace {
	if label == pilotLabel {
		return p.pilot
	}
	return p.targets[label]
}

func (p *portal) enablePilot(dir string) error {
	pem, err := os.ReadFile(dir + "ca.crt")
	roots := x509.NewCertPool()
	if err != nil || !roots.AppendCertsFromPEM(pem) {
		return failed
	}
	w := &workspace{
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
