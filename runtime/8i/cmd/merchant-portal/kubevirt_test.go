package main

import (
	"bytes"
	"context"
	"crypto/tls"
	"encoding/pem"
	"fmt"
	"log"
	"net"
	"net/http"
	"net/http/httptest"
	"net/url"
	"os"
	"slices"
	"strings"
	"sync/atomic"
	"syscall"
	"testing"
	"time"

	"github.com/coder/websocket"
)

func TestHumanConsole(t *testing.T) {
	ctx, cancel := context.WithTimeout(context.Background(), 10*time.Second)
	defer cancel()
	p := fixture(t, nil)
	p.sessions["owner"] = session{"good", time.Now().Add(time.Minute)}
	p.sessions["other"] = session{"good", time.Now().Add(time.Minute)}
	p.sessions["tenant"] = session{"tenant", time.Now().Add(time.Minute)}
	payload := `{"workspace":"chrome:agent001"}`
	if post(p.handler(), "/operator/take", "owner", "", payload).Code != 403 {
		t.Fatal("pilot active by default")
	}
	dir := t.TempDir() + "/"
	write := func(name string, b []byte) {
		t.Helper()
		if err := os.WriteFile(dir+name, b, 0600); err != nil {
			t.Fatal(err)
		}
	}
	var calls atomic.Int32
	api := httptest.NewTLSServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		n := calls.Add(1)
		want := "Bearer second"
		if n == 1 {
			want = "Bearer first"
		}
		if r.Method != "GET" || r.URL.RequestURI() != "/apis/subresources.kubevirt.io/v1/namespaces/re8ch-desktop/virtualmachineinstances/catalog-662f6c7993fb8e3fe5802b98/vnc?preserveSession=false" || r.Header.Get("Cookie") != "" || r.Header.Get("Origin") != "" || r.Header.Get("Authorization") != want || r.Header.Get("Sec-WebSocket-Protocol") != "plain.kubevirt.io" {
			t.Error("unexpected upstream request")
			w.WriteHeader(403)
			return
		}
		if n == 2 {
			http.Redirect(w, r, "/redirect", http.StatusFound)
			return
		}
		upstream, err := websocket.Accept(w, r, &websocket.AcceptOptions{Subprotocols: []string{"plain.kubevirt.io"}})
		if err != nil {
			return
		}
		defer upstream.CloseNow()
		for {
			typ, data, err := upstream.Read(ctx)
			if err != nil {
				return
			}
			if typ != websocket.MessageBinary {
				t.Error("not binary")
				return
			}
			if upstream.Write(ctx, typ, data) != nil {
				return
			}
		}
	}))
	defer api.Close()
	if p.enablePilot(dir) == nil {
		t.Fatal("missing projection")
	}
	write("ca.crt", pem.EncodeToMemory(&pem.Block{Type: "CERTIFICATE", Bytes: api.Certificate().Raw}))
	if p.enablePilot(dir) == nil {
		t.Fatal("missing token")
	}
	write("token", []byte("first"))
	if err := p.enablePilot(dir); err != nil {
		t.Fatal(err)
	}
	if p.targets[pilotLabel] != nil || slices.Contains(p.labels, pilotLabel) {
		t.Fatal("pilot visible to MCP")
	}
	if !strings.HasPrefix(p.pilot.host, "https://kubernetes.default.svc/") {
		t.Fatal("unexpected authority")
	}
	p.pilot.host = strings.Replace(p.pilot.host, "https://kubernetes.default.svc", api.URL, 1)
	h := p.handler()
	if w := post(h, "/operator/list", "owner", "", "{}"); w.Code != 200 || !strings.Contains(w.Body.String(), pilotLabel) {
		t.Fatal("pilot unavailable to owner")
	}
	if post(h, "/operator/take", "tenant", "", payload).Code != 401 || post(h, "/operator/take", "owner", "", payload).Code != 200 {
		t.Fatal("takeover guard")
	}
	if post(h, "/operator/open", "owner", "", payload).Code != 400 {
		t.Fatal("unsupported operation")
	}
	// Client EOF can precede deferred upstream close and stream release.
	// Synchronize on the original handler returning before the next handshake.
	ownerDone := make(chan struct{})
	srv := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		cookie, err := r.Cookie(sessionCookie)
		if err == nil && cookie.Value == "owner" {
			defer close(ownerDone)
		}
		h.ServeHTTP(w, r)
	}))
	defer srv.Close()
	dial := func(id string, status int) *websocket.Conn {
		t.Helper()
		hdr := http.Header{"Origin": {origin}, "Cookie": {sessionCookie + "=" + id}}
		c, resp, err := websocket.Dial(ctx, srv.URL+desktopPath+"?workspace="+url.QueryEscape(pilotLabel), &websocket.DialOptions{HTTPHeader: hdr, Subprotocols: []string{"binary"}})
		if resp == nil || resp.StatusCode != status || (status == 101) != (err == nil) {
			t.Fatalf("handshake mismatch for %d: %v", status, err)
		}
		return c
	}
	dial("tenant", 401)
	dial("other", 409)
	c := dial("owner", 101)
	defer c.CloseNow()
	if c.Subprotocol() != "binary" {
		t.Fatal("client protocol")
	}
	if err := c.Write(ctx, websocket.MessageBinary, []byte("RFB 003.008\n")); err != nil {
		t.Fatal(err)
	}
	typ, raw, err := c.Read(ctx)
	if err != nil || typ != websocket.MessageBinary || string(raw) != "RFB 003.008\n" {
		t.Fatal("relay failed")
	}
	if post(h, "/operator/logout", "owner", "", "{}").Code != 204 {
		t.Fatal("logout failed")
	}
	if _, _, err = c.Read(ctx); err == nil || ctx.Err() != nil {
		t.Fatal("stream survived logout")
	}
	select {
	case <-ownerDone:
	case <-ctx.Done():
		t.Fatal("owner handler did not release the console after logout")
	}
	if post(h, "/operator/take", "other", "", payload).Code != 200 {
		t.Fatal("stale owner")
	}
	write("token", []byte("second"))
	dial("other", 502)
	if calls.Load() != 2 {
		t.Fatal("redirect was followed")
	}
	write("token", []byte("bad\nvalue"))
	dial("other", 502)
	if calls.Load() != 2 {
		t.Fatal("invalid authorization forwarded")
	}
}

func TestConsoleFailureRedaction(t *testing.T) {
	var output bytes.Buffer
	prev := log.Writer()
	log.SetOutput(&output)
	defer log.SetOutput(prev)
	for _, tc := range []struct {
		status   int
		err      error
		category string
	}{
		{0, nil, "local"},
		{0, &net.DNSError{Name: "private.invalid"}, "dns"},
		{0, &tls.CertificateVerificationError{Err: fmt.Errorf("private")}, "tls_certificate"},
		{0, context.DeadlineExceeded, "timeout"},
		{0, syscall.ECONNREFUSED, "refused"},
		{0, syscall.ECONNRESET, "reset"},
		{0, fmt.Errorf("private"), "transport"},
		{101, fmt.Errorf("private"), "upgrade"},
		{403, fmt.Errorf("private"), "http"},
		{502, fmt.Errorf("private"), "http"},
	} {
		output.Reset()
		var response *http.Response
		if tc.status > 0 {
			response = &http.Response{StatusCode: tc.status, Status: "private", Header: http.Header{"Authorization": {"Bearer private"}}}
		}
		err := tc.err
		if err != nil {
			err = fmt.Errorf("private: %w", err)
		}
		consoleFailure("handshake", response, err)
		want := fmt.Sprintf("merchant_vnc stage=handshake category=%s status=%d\n", tc.category, tc.status)
		if !strings.HasSuffix(output.String(), want) || strings.Contains(output.String(), "private") {
			t.Error("unexpected diagnostic or leaked detail", tc.category)
		}
	}
}
