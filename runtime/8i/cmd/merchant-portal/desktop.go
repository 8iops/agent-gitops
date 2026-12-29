package main

import (
	"context"
	"net/http"
	"net/url"
	"strings"
	"time"

	"github.com/coder/websocket"
)

const desktopPath = "/operator/desktop"

// The browser cookie and all incoming headers terminate here. The fixed
// endpoint receives only the portal's own upstream authentication and binary RFB.
func (p *portal) desktop(w http.ResponseWriter, r *http.Request) {
	if r.Method != "GET" || len(r.Header.Values("Origin")) != 1 || r.Header.Get("Origin") != p.origin || len(r.Header.Values("Authorization")) != 0 || !strings.EqualFold(r.Header.Get("Upgrade"), "websocket") || r.Header.Get("Sec-WebSocket-Protocol") != "binary" {
		w.WriteHeader(403)
		return
	}
	q, err := url.ParseQuery(r.URL.RawQuery)
	if err != nil || len(q) != 1 || len(q["workspace"]) != 1 {
		w.WriteHeader(400)
		return
	}
	target := p.operatorTarget(q.Get("workspace"))
	if target == nil {
		w.WriteHeader(403)
		return
	}
	cookies := r.CookiesNamed(sessionCookie)
	if len(cookies) != 1 {
		w.WriteHeader(401)
		return
	}
	id := cookies[0].Value
	p.mu.Lock()
	s := p.sessions[id]
	p.mu.Unlock()
	if !p.live(id) || !p.trusted(r.Context(), s.token) {
		w.WriteHeader(401)
		return
	}
	ctx, cancel := context.WithDeadline(r.Context(), s.until)
	defer cancel()
	target.mu.Lock()
	if target.owner != id || !target.paused || target.operatorBusy || target.stream != nil || !p.live(id) {
		target.mu.Unlock()
		w.WriteHeader(409)
		return
	}
	target.stream = cancel
	target.mu.Unlock()
	defer func() { target.mu.Lock(); target.stream = nil; target.mu.Unlock() }()
	if target.ownerDial != nil {
		p.ownerDesktop(ctx, cancel, w, r, target, id, s)
		return
	}
	endpoint := target.host + desktopPath
	options := &websocket.DialOptions{HTTPClient: target.client, Subprotocols: []string{"binary"}}
	if target.consoleToken != "" {
		endpoint = target.host
		options, err = target.consoleOptions()
		if err != nil {
			consoleFailure("projection", nil, nil)
			w.WriteHeader(502)
			return
		}
	}
	upstream, response, err := websocket.Dial(ctx, endpoint, options)
	if err != nil {
		if target.consoleToken != "" && ctx.Err() == nil {
			consoleFailure("handshake", response, err)
		}
		w.WriteHeader(502)
		return
	}
	defer upstream.CloseNow()
	if target.consoleToken != "" && upstream.Subprotocol() != pilotProtocol {
		consoleFailure("subprotocol", response, nil)
		w.WriteHeader(502)
		return
	}
	if ctx.Err() != nil || !p.live(id) {
		w.WriteHeader(401)
		return
	}
	client, err := websocket.Accept(w, r, &websocket.AcceptOptions{OriginPatterns: []string{strings.TrimPrefix(p.origin, "https://")}, Subprotocols: []string{"binary"}})
	if err != nil {
		return
	}
	defer client.CloseNow()
	client.SetReadLimit(128 << 10)
	upstream.SetReadLimit(8 << 20)
	relay := func(dst, src *websocket.Conn) {
		defer cancel()
		for {
			typ, b, err := src.Read(ctx)
			if err != nil || typ != websocket.MessageBinary || !p.live(id) || ctx.Err() != nil {
				return
			}
			if dst.Write(ctx, typ, b) != nil {
				return
			}
		}
	}
	go relay(client, upstream)
	go relay(upstream, client)
	p.watchDesktop(ctx, client, id, s)
}
func (p *portal) watchDesktop(ctx context.Context, client *websocket.Conn, id string, s session) {
	ticker := time.NewTicker(15 * time.Second)
	defer ticker.Stop()
	for {
		select {
		case <-ctx.Done():
			return
		case <-ticker.C:
			if !p.live(id) || !p.trusted(ctx, s.token) {
				return
			}
			probe, stop := context.WithTimeout(ctx, 5*time.Second)
			err := client.Ping(probe)
			stop()
			if err != nil {
				return
			}
		}
	}
}
