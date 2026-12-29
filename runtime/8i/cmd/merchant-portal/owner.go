package main

import (
	"context"
	"io"
	"net"
	"net/http"
	"strings"
	"time"

	"github.com/coder/websocket"
)

const codexOwnerLabel = "owner:codex"
const codexOwnerAddress = "catalog-8730a939f4e5fc173bc9b708.re8ch-merchant-owner.svc.cluster.local:5900"

// This display is deliberately absent from the agent registry.
func (p *portal) enableCodexOwner() {
	p.codexOwner = &workspace{control: &control{}, platform: "owner", account: "codex", ownerDial: func(ctx context.Context) (net.Conn, error) {
		d := net.Dialer{Timeout: 5 * time.Second}
		return d.DialContext(ctx, "tcp", codexOwnerAddress)
	}}
}

// Pin RFB 3.8 with exactly one security type (None). The private listener
// must never request credentials through the portal.
func exchangeRFB(src, dst net.Conn, want string) bool {
	b := make([]byte, len(want))
	if _, err := io.ReadFull(src, b); err != nil || string(b) != want {
		return false
	}
	_, err := dst.Write(b)
	return err == nil
}

func (p *portal) ownerDesktop(ctx context.Context, cancel context.CancelFunc, w http.ResponseWriter, r *http.Request, target *workspace, id string, s session) {
	upstream, err := target.ownerDial(ctx)
	if err != nil {
		w.WriteHeader(502)
		return
	}
	defer upstream.Close()
	stop := context.AfterFunc(ctx, func() { upstream.Close() })
	defer stop()
	if !p.live(id) || ctx.Err() != nil {
		w.WriteHeader(401)
		return
	}
	client, err := websocket.Accept(w, r, &websocket.AcceptOptions{OriginPatterns: []string{strings.TrimPrefix(p.origin, "https://")}, Subprotocols: []string{"binary"}})
	if err != nil {
		return
	}
	defer client.CloseNow()
	stream := websocket.NetConn(ctx, client, websocket.MessageBinary)
	client.SetReadLimit(128 << 10)
	deadline := time.Now().Add(10 * time.Second)
	upstream.SetDeadline(deadline)
	stream.SetDeadline(deadline)
	const version = "RFB 003.008\n"
	if !exchangeRFB(upstream, stream, version) ||
		!exchangeRFB(stream, upstream, version) ||
		!exchangeRFB(upstream, stream, "\x01\x01") ||
		!exchangeRFB(stream, upstream, "\x01") ||
		!exchangeRFB(upstream, stream, "\x00\x00\x00\x00") {
		return
	}
	upstream.SetDeadline(time.Time{})
	stream.SetDeadline(time.Time{})
	relay := func(dst, src net.Conn) { defer cancel(); _, _ = io.Copy(dst, src) }
	go relay(stream, upstream)
	go relay(upstream, stream)
	p.watchDesktop(ctx, client, id, s)
}
