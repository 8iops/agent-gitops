package main

import (
	"bufio"
	"bytes"
	"crypto/tls"
	"encoding/binary"
	"errors"
	"io"
	"maps"
	"net"
	"os"
	"slices"
	"strings"
	"time"
)

const upstream = "mihomos-node-cn-local.egress-fabric.svc.cluster.local:17891"

var chromeProfile = []string{
	"accounts.google.com", "accounts.gstatic.com", "oauth2.googleapis.com", "www.gstatic.com",
	"enclave.ua5v.com", "cryptauthvault.googleapis.com", "clients4.google.com",
}

var platforms = map[string][]string{
	":18081": slices.Concat([]string{"business.facebook.com", "connect.facebook.net", "static.xx.fbcdn.net", "www.facebook.com", "www.google.com"}, chromeProfile),
	":18082": {"accounts.google.com", "accounts.gstatic.com", "accounts.youtube.com", "i.ytimg.com", "studio.youtube.com", "www.gstatic.com", "www.youtube.com"},
	":18083": {"static.cdninstagram.com", "www.facebook.com", "www.instagram.com"},
	":18084": {"lf16-tiktok-web.ttwstatic.com", "sf16-website-login.neutral.ttwstatic.com", "www.tiktok.com"},
	":18085": {"accounts.google.com", "app.metricool.com", "metricool.com", "static.metricool.com", "www.gstatic.com"},
}

var denied = errors.New("denied")

func line(r *bufio.Reader) (string, error) {
	b, err := r.ReadSlice('\n')
	if err != nil || !bytes.HasSuffix(b, []byte("\r\n")) {
		return "", denied
	}
	for _, c := range b[:len(b)-2] {
		if c < 32 || c > 126 {
			return "", denied
		}
	}
	return string(b[:len(b)-2]), nil
}

// Only accept the narrow CONNECT grammar used by Chromium. No original
// headers, authentication, body framing or pipelined requests are proxied.
func destination(r *bufio.Reader, hosts []string) (string, error) {
	first, err := line(r)
	parts := strings.Split(first, " ")
	if err != nil || len(parts) != 3 || parts[0] != "CONNECT" || parts[2] != "HTTP/1.1" {
		return "", denied
	}
	host, ok := strings.CutSuffix(parts[1], ":443")
	if !ok || !slices.Contains(hosts, host) {
		return "", denied
	}
	seen := map[string]bool{}
	for {
		h, err := line(r)
		if err != nil {
			return "", denied
		}
		if h == "" {
			break
		}
		key, value, ok := strings.Cut(h, ":")
		key = strings.ToLower(key)
		value = strings.Trim(value, " ")
		if !ok || seen[key] || value == "" {
			return "", denied
		}
		seen[key] = true
		switch key {
		case "host":
			if value != parts[1] {
				return "", denied
			}
		case "user-agent":
		case "connection", "proxy-connection":
			if !strings.EqualFold(value, "keep-alive") {
				return "", denied
			}
		default:
			return "", denied
		}
	}
	if !seen["host"] || r.Buffered() != 0 {
		return "", denied
	}
	return host, nil
}

type helloReader struct {
	net.Conn
	reader *bytes.Reader
}

func (c helloReader) Read(b []byte) (int, error)  { return c.reader.Read(b) }
func (c helloReader) Write(b []byte) (int, error) { return len(b), nil }

// Buffer exactly one complete ClientHello, including fragmented records.
// Let crypto/tls validate its structure without terminating the real TLS
// session or writing handshake data to either socket.
func hello(c net.Conn, host string) ([]byte, error) {
	var raw, handshake bytes.Buffer
	for records := 0; records < 16; records++ {
		var header [5]byte
		if _, err := io.ReadFull(c, header[:]); err != nil || header[0] != 22 || header[1] != 3 || header[2] < 1 || header[2] > 3 {
			return nil, denied
		}
		n := int(binary.BigEndian.Uint16(header[3:]))
		if n == 0 || n > 16384 || handshake.Len()+n > 65536 {
			return nil, denied
		}
		raw.Write(header[:])
		if _, err := io.CopyN(io.MultiWriter(&raw, &handshake), c, int64(n)); err != nil {
			return nil, denied
		}
		b := handshake.Bytes()
		if len(b) < 4 {
			continue
		}
		if b[0] != 1 {
			return nil, denied
		}
		size := 4 + int(binary.BigEndian.Uint32(b[:4])&0xffffff)
		if len(b) < size {
			continue
		}
		if len(b) != size {
			return nil, denied
		}
		valid := false
		parser := tls.Server(helloReader{c, bytes.NewReader(raw.Bytes())}, &tls.Config{MinVersion: tls.VersionTLS12, GetConfigForClient: func(info *tls.ClientHelloInfo) (*tls.Config, error) {
			valid = info.ServerName == host
			return nil, denied
		}})
		_ = parser.Handshake()
		if valid {
			return raw.Bytes(), nil
		}
		break
	}
	return nil, denied
}

func records(dst io.Writer, src io.Reader) {
	var h [5]byte
	buf := make([]byte, 18432)
	for {
		if _, err := io.ReadFull(src, h[:]); err != nil || h[0] < 20 || h[0] > 23 || h[1] != 3 || h[2] != 3 {
			return
		}
		n := int(binary.BigEndian.Uint16(h[3:]))
		if n > len(buf) {
			return
		}
		if _, err := io.ReadFull(src, buf[:n]); err != nil {
			return
		}
		if _, err := dst.Write(h[:]); err != nil {
			return
		}
		if _, err := dst.Write(buf[:n]); err != nil {
			return
		}
	}
}

func handle(c net.Conn, hosts []string, dial func() (net.Conn, error)) {
	defer c.Close()
	deadline := time.Now().Add(12 * time.Second)
	c.SetDeadline(deadline)
	host, err := destination(bufio.NewReaderSize(c, 8192), hosts)
	if err != nil {
		io.WriteString(c, "HTTP/1.1 403 Forbidden\r\nConnection: close\r\nContent-Length: 0\r\n\r\n")
		return
	}
	if _, err = io.WriteString(c, "HTTP/1.1 200 Connection Established\r\n\r\n"); err != nil {
		return
	}
	start, err := hello(c, host)
	if err != nil {
		return
	}
	peer, err := dial()
	if err != nil {
		return
	}
	defer peer.Close()
	peer.SetDeadline(deadline)
	if _, err = io.WriteString(peer, "CONNECT "+host+":443 HTTP/1.1\r\nHost: "+host+":443\r\n\r\n"); err != nil {
		return
	}
	response := bufio.NewReader(peer)
	status, err := line(response)
	if err != nil || !strings.HasPrefix(status, "HTTP/1.1 200 ") {
		return
	}
	for i := 0; ; i++ {
		h, err := line(response)
		if err != nil || i > 32 {
			return
		}
		if h == "" {
			break
		}
	}
	if response.Buffered() != 0 {
		return
	}
	if _, err = peer.Write(start); err != nil {
		return
	}
	end := time.Now().Add(time.Hour)
	peer.SetDeadline(end)
	c.SetDeadline(end)
	go func() { records(peer, c); peer.Close() }()
	io.Copy(c, peer)
}

func serve(l net.Listener, hosts []string) {
	slots := make(chan struct{}, 96)
	for {
		c, err := l.Accept()
		if err != nil {
			panic("listener failed")
		}
		select {
		case slots <- struct{}{}:
			go func() {
				defer func() { <-slots }()
				handle(c, hosts, func() (net.Conn, error) { return net.DialTimeout("tcp", upstream, 5*time.Second) })
			}()
		default:
			c.Close()
		}
	}
}

func listeners(pilot string) map[string][]string {
	ports := maps.Clone(platforms)
	if pilot == "agent001" {
		ports[":18086"] = chromeProfile
	}
	return ports
}

func main() {
	for address, hosts := range listeners(os.Getenv("MERCHANT_CHROME_PILOT")) {
		l, err := net.Listen("tcp", address)
		if err != nil {
			panic("listener unavailable")
		}
		go serve(l, hosts)
	}
	select {}
}
