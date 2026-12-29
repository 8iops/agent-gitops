package main

import (
	"context"
	"io"
	"net"
	"net/http"
	"net/http/httptest"
	"slices"
	"strings"
	"testing"
	"time"

	"github.com/coder/websocket"
)

func TestOwnerConsole(t *testing.T) {
	ctx, cancel := context.WithTimeout(context.Background(), 5*time.Second)
	defer cancel()
	p := fixture(t, nil)
	for _, id := range []string{"good", "tenant", "other", "role"} {
		p.sessions[id] = session{id, time.Now().Add(time.Minute)}
	}
	h := p.handler()
	const payload = `{"workspace":"owner:codex"}`
	if post(h, "/operator/take", "good", "", payload).Code != 403 {
		t.Fatal("not default off")
	}
	p.enableCodexOwner()
	h = p.handler()
	if p.targets[codexOwnerLabel] != nil || slices.Contains(p.labels, codexOwnerLabel) || !slices.Contains(p.operatorLabels(), codexOwnerLabel) {
		t.Fatal("owner registry boundary")
	}
	if w := rpc(h, "observe", payload); !strings.Contains(w.Body.String(), `"isError":true`) {
		t.Fatal("agent access", w.Body.String())
	}
	if post(h, "/operator/open", "good", "", payload).Code != 400 || post(h, "/operator/take", "", "good", payload).Code != 403 {
		t.Fatal("unexpected operation")
	}
	a, b := net.Pipe()
	defer b.Close()
	b.SetDeadline(time.Now().Add(4 * time.Second))
	p.codexOwner.ownerDial = func(context.Context) (net.Conn, error) { return a, nil }
	srv := httptest.NewServer(h)
	defer srv.Close()
	dial := func(id string, want int) *websocket.Conn {
		t.Helper()
		c, r, err := websocket.Dial(ctx, srv.URL+desktopPath+"?workspace=owner:codex", &websocket.DialOptions{HTTPHeader: http.Header{"Cookie": {sessionCookie + "=" + id}, "Origin": {origin}}, Subprotocols: []string{"binary"}})
		if r == nil || r.StatusCode != want || (err == nil) != (want == 101) {
			t.Fatalf("%s want %d: %v", id, want, err)
		}
		return c
	}
	dial("good", 409)
	for _, id := range []string{"tenant", "other", "role"} {
		dial(id, 401)
	}
	if post(h, "/operator/take", "good", "", payload).Code != 200 {
		t.Fatal("take")
	}
	c := dial("good", 101)
	defer c.CloseNow()
	dial("good", 409)
	stream := websocket.NetConn(ctx, c, websocket.MessageBinary)
	pass := func(src, dst net.Conn, data string) {
		t.Helper()
		if _, err := src.Write([]byte(data)); err != nil {
			t.Fatal(err)
		}
		buf := make([]byte, len(data))
		if _, err := io.ReadFull(dst, buf); err != nil || string(buf) != data {
			t.Fatal("RFB mismatch", err)
		}
	}
	pass(b, stream, "RFB 003.008\n")
	pass(stream, b, "RFB 003.008\n")
	pass(b, stream, "\x01\x01")
	pass(stream, b, "\x01")
	pass(b, stream, "\x00\x00\x00\x00")
	pass(stream, b, "\x01")
	pass(b, stream, "display")
	if post(h, "/operator/resume", "good", "", payload).Code != 200 {
		t.Fatal("release")
	}
	if _, err := b.Read(make([]byte, 1)); err != io.EOF {
		t.Fatal("private socket not closed", err)
	}
}
func TestOwnerRejectsPasswordPrompt(t *testing.T) {
	a, b := net.Pipe()
	defer a.Close()
	defer b.Close()
	a.SetDeadline(time.Now().Add(time.Second))
	go b.Write([]byte{1, 2})
	if exchangeRFB(a, nil, "\x01\x01") {
		t.Fatal("password authentication accepted")
	}
}
