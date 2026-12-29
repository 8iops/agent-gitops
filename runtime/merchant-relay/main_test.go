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

func TestYouTubeAccountRedirect(t *testing.T) {
	const redirect = "accounts.youtube.com"
	s := strings.ReplaceAll(request, host, redirect) + "\r\n"
	for port, hosts := range platforms {
		got, err := destination(bufio.NewReader(strings.NewReader(s)), hosts)
		if port == ":18082" {
			if err != nil || got != redirect {
				t.Errorf("YouTube redirect denied: %v", err)
			}
		} else if err == nil {
			t.Errorf("%s allowed YouTube account redirect", port)
		}
	}
}

func TestMetricoolScope(t *testing.T) {
	for _, name := range []string{"metricool.com", "app.metricool.com", "static.metricool.com", "accounts.google.com", "www.gstatic.com", "accounts.youtube.com", "studio.youtube.com", "unlisted.metricool.com", "example.invalid"} {
		raw := strings.ReplaceAll(request, host, name) + "\r\n"
		for port, hosts := range platforms {
			var allowed bool
			switch name {
			case "metricool.com", "app.metricool.com", "static.metricool.com":
				allowed = port == ":18085"
			case "accounts.google.com", "www.gstatic.com":
				allowed = port == ":18085" || port == ":18082" || port == ":18081"
			case "accounts.youtube.com", "studio.youtube.com":
				allowed = port == ":18082"
			}
			_, err := destination(bufio.NewReader(strings.NewReader(raw)), hosts)
			if (err == nil) != allowed {
				t.Errorf("%s %s: want allowed=%t, got %v", port, name, allowed, err)
			}
		}
	}
	if len(platforms[":18085"]) != 5 {
		t.Fatal("Metricool listener requires exactly five hosts")
	}
}

func TestPolicy(t *testing.T) {
	for port, hosts := range platforms {
		for _, name := range hosts {
			s := "CONNECT " + name + ":443 HTTP/1.1\r\nHost: " + name + ":443\r\nProxy-Connection: keep-alive\r\nUser-Agent: Chrome\r\n\r\n"
			if got, err := destination(bufio.NewReader(strings.NewReader(s)), hosts); err != nil || got != name {
				t.Error(port, name)
			}
		}
	}
	for _, s := range []string{
		strings.ReplaceAll(request, host, "www.youtube.com"), strings.ReplaceAll(request, host, "127.0.0.1"), strings.ReplaceAll(request, host, "[::1]"),
		strings.ReplaceAll(request, host, "www.instagram.com.evil"), strings.ReplaceAll(request, host, "user@"+host),
		strings.ReplaceAll(request, ":443", ":80"), strings.ReplaceAll(request, ":443", ":443:443"), strings.ReplaceAll(request, ":443", ""),
		strings.ReplaceAll(request, "CONNECT", "GET"), strings.ReplaceAll(request, "HTTP/1.1", "HTTP/1.0"),
		strings.ReplaceAll(request, "\r\n", "\n"), strings.Replace(request, host, "www.facebook.com", 1),
		request + "Host: www.instagram.com:443\r\n", request + "Transfer-Encoding: chunked\r\n", request + "Content-Length: 0\r\n",
		request + "Proxy-Authorization: secret\r\n", request + " User-Agent: smuggled\r\n", request + "User-Agent: a\rb\r\n",
		request + "\r\n" + request, request + "User-Agent: " + strings.Repeat("x", 9000) + "\r\n",
	} {
		if _, err := destination(bufio.NewReaderSize(strings.NewReader(s+"\r\n"), 8192), platforms[":18083"]); err == nil {
			t.Error("unexpected destination accepted")
		}
	}
}

func connect(t *testing.T, dial func() (net.Conn, error)) net.Conn {
	t.Helper()
	c, peer := net.Pipe()
	t.Cleanup(func() { c.Close() })
	c.SetDeadline(time.Now().Add(4 * time.Second))
	go handle(peer, platforms[":18083"], dial)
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
			for _, want := range strings.Split(request, "\r\n") {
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

func TestChromePilot(t *testing.T) {
	const port = ":18086"
	enabled := listeners("agent001")
	for _, flag := range []string{"", "true", "agent002", "agent001 "} {
		if _, ok := listeners(flag)[port]; ok {
			t.Fatal("unexpected pilot listener")
		}
	}
	if len(enabled) != len(platforms)+1 {
		t.Fatal("pilot must be additive")
	}
	for k, v := range platforms {
		if !slices.Equal(enabled[k], v) {
			t.Fatal("changed existing platform", k)
		}
	}
	allow := []string{
		"accounts.google.com", "accounts.gstatic.com", "oauth2.googleapis.com", "www.gstatic.com",
		"enclave.ua5v.com", "cryptauthvault.googleapis.com", "clients4.google.com",
	}
	if !slices.Equal(enabled[port], allow) {
		t.Fatal("unexpected Chrome hosts")
	}
	for _, name := range append(allow, "ua5v.com", "other.ua5v.com", "enclave.ua5v.com.invalid", "cryptauthvault.googleapis.com.invalid", "clients4.google.com.invalid", "www.google.com", "www.googleapis.com", "app.metricool.com", "accounts.youtube.com", "accounts.google.com.invalid", "127.0.0.1", "[::1]", "169.254.169.254") {
		raw := strings.ReplaceAll(request, host, name) + "\r\n"
		_, err := destination(bufio.NewReader(strings.NewReader(raw)), enabled[port])
		if (err == nil) != slices.Contains(allow, name) {
			t.Errorf("unexpected Chrome destination verdict for %s", name)
		}
	}
}

func TestProfileTargetsStayOnMetaAndPilotTLS(t *testing.T) {
	for _, name := range []string{"enclave.ua5v.com", "cryptauthvault.googleapis.com", "clients4.google.com"} {
		for port, allowed := range listeners("agent001") {
			for _, destinationPort := range []string{"443", "80", "8443"} {
				raw := strings.ReplaceAll(request, host+":443", name+":"+destinationPort) + "\r\n"
				_, err := destination(bufio.NewReader(strings.NewReader(raw)), allowed)
				if (err == nil) != ((port == ":18086" || port == ":18081") && destinationPort == "443") {
					t.Errorf("unexpected %s verdict for %s:%s", port, name, destinationPort)
				}
			}
		}
	}
}

func TestMetaProfile(t *testing.T) {
	for _, name := range append(slices.Clone(chromeProfile), "business.facebook.com", "accounts.google.com.invalid", "169.254.169.254") {
		raw := strings.ReplaceAll(request, host, name) + "\r\n"
		_, err := destination(bufio.NewReader(strings.NewReader(raw)), listeners("")[":18081"])
		if (err == nil) != (slices.Contains(chromeProfile, name) || name == "business.facebook.com") {
			t.Errorf("unexpected Meta verdict: %s", name)
		}
	}
}

func TestMetaLanding(t *testing.T) {
	for port, hosts := range listeners("agent001") {
		for _, target := range []string{"www.google.com:443", "www.google.com:80", "www.google.com.invalid:443"} {
			raw := strings.ReplaceAll(request, host+":443", target) + "\r\n"
			_, err := destination(bufio.NewReader(strings.NewReader(raw)), hosts)
			if (err == nil) != (port == ":18081" && target == "www.google.com:443") {
				t.Errorf("%s %s", port, target)
			}
		}
	}
}
