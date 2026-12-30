package main

import (
	"bufio"
	"crypto/tls"
	"io"
	"net"
	"net/http"
	"net/http/httptest"
	"slices"
	"strings"
	"testing"
	"time"
)

const host = "www.instagram.com"
const request = "CONNECT www.instagram.com:443 HTTP/1.1\r\nHost: www.instagram.com:443\r\n"

func TestPolicy(t *testing.T) {
	for _, name := range []string{"www.google.com", "accounts.google.com", "store.example.org", "cdn.other-shop.co.uk"} {
		raw := strings.ReplaceAll(request, host, name) + "\r\n"
		if got, err := destination(bufio.NewReader(strings.NewReader(raw))); err != nil || got != name {
			t.Error(name)
		}
	}
	for _, s := range []string{
		strings.ReplaceAll(request, host, "metadata.google.internal"), strings.ReplaceAll(request, host, "127.0.0.1"), strings.ReplaceAll(request, host, "[::1]"),
		strings.ReplaceAll(request, host, "service.cluster.local"), strings.ReplaceAll(request, host, "user@"+host),
		strings.ReplaceAll(request, ":443", ":80"), strings.ReplaceAll(request, ":443", ":443:443"), strings.ReplaceAll(request, ":443", ""),
		strings.ReplaceAll(request, "CONNECT", "GET"), strings.ReplaceAll(request, "HTTP/1.1", "HTTP/1.0"),
		strings.ReplaceAll(request, "\r\n", "\n"), strings.Replace(request, host, "www.facebook.com", 1),
		request + "Host: www.instagram.com:443\r\n", request + "Transfer-Encoding: chunked\r\n", request + "Content-Length: 0\r\n",
		request + "Proxy-Authorization: secret\r\n", request + " User-Agent: smuggled\r\n", request + "User-Agent: a\rb\r\n",
		request + "\r\n" + request, request + "User-Agent: " + strings.Repeat("x", 9000) + "\r\n",
	} {
		if _, err := destination(bufio.NewReaderSize(strings.NewReader(s+"\r\n"), 8192)); err == nil {
			t.Error("unexpected destination accepted")
		}
	}
}

func connect(t *testing.T, dial func() (net.Conn, error)) net.Conn {
	t.Helper()
	c, peer := net.Pipe()
	t.Cleanup(func() { c.Close() })
	c.SetDeadline(time.Now().Add(4 * time.Second))
	go handle(peer, func(string) (string, error) { return "8.8.8.8", nil }, dial)
	if _, err := io.WriteString(c, request+"Proxy-Connection: keep-alive\r\nUser-Agent: browser\r\n\r\n"); err != nil {
		t.Fatal(err)
	}
	r := bufio.NewReader(c)
	if status, _ := line(r); status != "HTTP/1.1 200 Connection Established" {
		t.Fatal("CONNECT rejected")
	}
	if end, err := line(r); err != nil || end != "" {
		t.Fatal("response headers")
	}
	return c
}
func TestNonTLSAndMismatchedSNI(t *testing.T) {
	for _, name := range []string{"", "www.facebook.com", "plain"} {
		c := connect(t, func() (net.Conn, error) { t.Error("unverified upstream dial"); return nil, denied })
		if name == "plain" {
			io.WriteString(c, "GET / HTTP/1.1\r\n\r\n")
			if _, err := c.Read(make([]byte, 1)); err == nil {
				t.Error("plaintext")
			}
		} else {
			if tls.Client(c, &tls.Config{ServerName: name, InsecureSkipVerify: true}).Handshake() == nil {
				t.Error("invalid SNI")
			}
		}
	}
}
func TestTunnel(t *testing.T) {
	srv := httptest.NewTLSServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) { io.WriteString(w, "ok") }))
	defer srv.Close()
	c := connect(t, func() (net.Conn, error) {
		a, b := net.Pipe()
		go func() {
			defer b.Close()
			b.SetDeadline(time.Now().Add(4 * time.Second))
			r := bufio.NewReader(b)
			for _, want := range strings.Split(strings.ReplaceAll(request, host, "8.8.8.8"), "\r\n") {
				if s, err := line(r); err != nil || s != want {
					t.Error("proxy header leak")
					return
				}
			}
			dst, err := net.Dial("tcp", srv.Listener.Addr().String())
			if err != nil {
				t.Error(err)
				return
			}
			defer dst.Close()
			io.WriteString(b, "HTTP/1.1 200 Connection established\r\n\r\n")
			go io.Copy(dst, b)
			io.Copy(b, dst)
		}()
		return a, nil
	})
	conn := tls.Client(c, &tls.Config{ServerName: host, InsecureSkipVerify: true})
	if err := conn.Handshake(); err != nil {
		t.Fatal(err)
	}
	io.WriteString(conn, "GET / HTTP/1.1\r\nHost: "+host+"\r\nConnection: close\r\n\r\n")
	b, err := io.ReadAll(conn)
	if err != nil || !strings.HasSuffix(string(b), "ok") {
		t.Fatal("invalid TLS roundtrip", err)
	}
}

func TestPilot(t *testing.T) {
	for _, flag := range []string{"", "true", "agent001", "agent002"} {
		if slices.Contains(listeners(flag), ":18086") != (flag == "agent001") {
			t.Error(flag)
		}
	}
}
func TestPinnedAnswer(t *testing.T) {
	for _, ip := range []string{"127.0.0.1", "0.0.0.0", "100.64.0.1", "10.68.0.1", "172.16.0.1", "192.168.1.1", "169.254.169.254", "198.18.0.1", "::1", "::ffff:10.0.0.1", "224.0.0.1", "8.8.4.4"} {
		got, err := answer(strings.NewReader(`{"Answer":[{"Type":1,"Data":"8.8.8.8"},{"Type":1,"Data":"` + ip + `"}]}`))
		if (err == nil) != (ip == "8.8.4.4") || err == nil && got != "8.8.8.8" {
			t.Fatal(ip)
		}
	}
}

func TestTunnelSlotsByListener(t *testing.T) {
	for port := 18081; port <= 18087; port++ {
		want := 96
		if port == 18081 {
			want = 384
		}
		slots := tunnelSlots(port)
		for i := 0; i < want; i++ {
			select {
			case slots <- struct{}{}:
			default:
				t.Fatalf("port %d full after %d slots, want %d", port, i, want)
			}
		}
		select {
		case slots <- struct{}{}:
			t.Fatalf("port %d exceeded %d slots", port, want)
		default:
		}
		if len(tunnelSlots(port)) != 0 {
			t.Fatal("listeners share occupied slots")
		}
	}
}
