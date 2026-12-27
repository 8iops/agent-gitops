package main

import (
	"context"
	"net/http"
	"net/http/httptest"
	"testing"
	"time"

	"github.com/coder/websocket"
)

func TestDesktop(t *testing.T) {
	ctx, cancel := context.WithTimeout(context.Background(), 8*time.Second)
	defer cancel()
	mock := httptest.NewTLSServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		if r.URL.RequestURI() != desktopPath || r.Header.Get("Cookie") != "" || r.Header.Get("Origin") != "" || r.Header.Get("Authorization") != "" {
			t.Error("forwarded untrusted metadata")
			w.WriteHeader(403)
			return
		}
		c, err := websocket.Accept(w, r, &websocket.AcceptOptions{Subprotocols: []string{"binary"}})
		if err != nil {
			return
		}
		defer c.CloseNow()
		for {
			typ, b, err := c.Read(ctx)
			if err != nil {
				return
			}
			if typ != websocket.MessageBinary {
				t.Error("non-binary input")
			}
			if c.Write(ctx, typ, b) != nil {
				return
			}
		}
	}))
	defer mock.Close()
	p := fixture(t, func(r *http.Request) (*http.Response, error) { return nil, failed })
	target := p.targets["wed2c:a"]
	target.host = mock.URL
	target.client = &http.Client{Timeout: time.Second, CheckRedirect: noRedirect, Transport: route(func(r *http.Request) (*http.Response, error) {
		if r.Method == "POST" {
			return reply("{}"), nil
		}
		return mock.Client().Transport.RoundTrip(r)
	})}
	p.sessions["owner"] = session{"good", time.Now().Add(time.Minute)}
	p.sessions["other"] = session{"good", time.Now().Add(time.Minute)}
	p.sessions["bad"] = session{"tenant", time.Now().Add(time.Minute)}
	h := p.handler()
	srv := httptest.NewServer(h)
	defer srv.Close()
	dial := func(site, id, query string, want int) *websocket.Conn {
		t.Helper()
		header := http.Header{"Origin": {site}, "Cookie": {sessionCookie + "=" + id}}
		c, resp, err := websocket.Dial(ctx, srv.URL+desktopPath+"?"+query, &websocket.DialOptions{HTTPHeader: header, Subprotocols: []string{"binary"}})
		if resp == nil || resp.StatusCode != want || (want == 101) != (err == nil) {
			t.Fatalf("unexpected handshake, want %d: %v", want, err)
		}
		return c
	}
	const q = "workspace=wed2c%3Aa"
	const a = `{"workspace":"wed2c:a"}`
	dial(origin, "owner", q, 409)
	if post(h, "/operator/take", "owner", "", a).Code != 200 {
		t.Fatal("take failed")
	}
	dial("https://other.example", "owner", q, 403)
	dial(origin, "owner", q+"&"+q, 400)
	dial(origin, "owner", q+"&url=x", 400)
	dial(origin, "bad", q, 401)
	dial(origin, "other", q, 409)
	dial(origin, "owner", "workspace=wed2c:b", 409)
	c := dial(origin, "owner", q, 101)
	defer c.CloseNow()
	dial(origin, "owner", q, 409)
	if err := c.Write(ctx, websocket.MessageBinary, []byte("RFB 003.008\n")); err != nil {
		t.Fatal(err)
	}
	typ, b, err := c.Read(ctx)
	if err != nil || typ != websocket.MessageBinary || string(b) != "RFB 003.008\n" {
		t.Fatal("relay failed", err)
	}
	if post(h, "/operator/resume", "owner", "", a).Code != 200 {
		t.Fatal("resume failed")
	}
	if _, _, err = c.Read(ctx); err == nil || ctx.Err() != nil {
		t.Fatal("stream not revoked on resume")
	}
}
