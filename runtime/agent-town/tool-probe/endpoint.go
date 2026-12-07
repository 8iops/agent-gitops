package main

import (
	"context"
	"encoding/json"
	"errors"
	"io"
	"net"
	"net/http"
	"net/netip"
	"os"
	"regexp"
	"strings"
	"syscall"
	"time"
)

const toolsHost = "tools.service.re8ch.com"
const modelPolicy = "1151257d6ab554611f67eec555d4892c9f1907294f978b40a959107d8bffd1ca"
const toolsPolicy = "dfd42002663580035a950c06cc8798c68941af5083728f3ad7a80aa9af9f4fb6"

var commitment = regexp.MustCompile(`^[a-f0-9]{64}$`)

type endpointLease struct {
	Host       string    `json:"hostname"`
	Port       int       `json:"port"`
	Addresses  []string  `json:"addresses"`
	Expires    time.Time `json:"expiresAt"`
	Policy     string    `json:"policyHash"`
	Resolution string    `json:"resolutionHash"`
}

func loadEndpoint(path string, now time.Time) (endpointLease, error) {
	if os.Geteuid() != 0 {
		return endpointLease{}, errors.New("root projection consumer required")
	}
	return loadEndpointOwned(path, now, 0)
}
func loadEndpointOwned(path string, now time.Time, ownerUID uint32) (endpointLease, error) {
	var v endpointLease
	bad := errors.New("controlled endpoint custody or lease rejected")
	if !strings.HasPrefix(path, "/") {
		return v, bad
	}
	fd, e := syscall.Open(path, syscall.O_RDONLY|syscall.O_NOFOLLOW, 0)
	if e != nil {
		return v, bad
	}
	f := os.NewFile(uintptr(fd), "endpoint")
	defer f.Close()
	info, e := f.Stat()
	if e != nil {
		return v, bad
	}
	owner, ok := info.Sys().(*syscall.Stat_t)
	if !ok || owner.Uid != ownerUID || !info.Mode().IsRegular() || (info.Mode().Perm() != 0400 && info.Mode().Perm() != 0600) {
		return v, bad
	}
	raw, e := io.ReadAll(io.LimitReader(f, 8193))
	if e != nil || len(raw) > 8192 {
		return v, bad
	}
	d := json.NewDecoder(strings.NewReader(string(raw)))
	d.DisallowUnknownFields()
	if d.Decode(&v) != nil || d.Decode(new(any)) != io.EOF || v.Host != toolsHost || v.Port != 443 || (v.Policy != modelPolicy && v.Policy != toolsPolicy) || !commitment.MatchString(v.Resolution) || !v.Expires.After(now) || v.Expires.Sub(now) > 120*time.Second || len(v.Addresses) < 1 || len(v.Addresses) > 4 {
		return v, bad
	}
	previous := ""
	for _, value := range v.Addresses {
		ip, e := netip.ParseAddr(value)
		if e != nil || !ip.Is4() || !ip.IsGlobalUnicast() || ip.IsPrivate() || value <= previous {
			return v, bad
		}
		for _, cidr := range []string{"0.0.0.0/8", "100.64.0.0/10", "127.0.0.0/8", "169.254.0.0/16", "192.0.0.0/24", "192.0.2.0/24", "192.88.99.0/24", "198.18.0.0/15", "198.51.100.0/24", "203.0.113.0/24", "224.0.0.0/3"} {
			if netip.MustParsePrefix(cidr).Contains(ip) {
				return v, bad
			}
		}
		previous = value
	}
	return v, nil
}

type endpointLeaseContextKey struct{}

type endpointTransport struct {
	File string
	Base *http.Transport
}
type leaseBody struct {
	io.ReadCloser
	cancel context.CancelFunc
}

func (b *leaseBody) Close() error { b.cancel(); return b.ReadCloser.Close() }
func (t *endpointTransport) RoundTrip(r *http.Request) (*http.Response, error) {
	if r.URL.Scheme != "https" || r.URL.Hostname() != toolsHost || (r.URL.Port() != "" && r.URL.Port() != "443") || (r.Host != "" && r.Host != r.URL.Host) || r.URL.User != nil || r.URL.Path != "/tenant-native/mcp" || r.URL.RawQuery != "" {
		return nil, errors.New("fixed tools HTTPS request required")
	}
	lease, e := loadEndpoint(t.File, time.Now())
	if e != nil {
		return nil, e
	}
	ctx, cancel := context.WithDeadline(context.WithValue(r.Context(), endpointLeaseContextKey{}, lease), lease.Expires)
	// Do not retain a connection to a superseded address across native renewals.
	t.Base.CloseIdleConnections()
	result, e := t.Base.RoundTrip(r.Clone(ctx))
	if e != nil {
		cancel()
		return nil, e
	}
	result.Body = &leaseBody{result.Body, cancel}
	return result, nil
}
func (t *endpointTransport) dial(ctx context.Context, network, address string) (net.Conn, error) {
	if network != "tcp" || address != toolsHost+":443" {
		return nil, errors.New("fixed tools TLS destination required")
	}
	lease, ok := ctx.Value(endpointLeaseContextKey{}).(endpointLease)
	if !ok || !lease.Expires.After(time.Now()) {
		return nil, errors.New("request-bound native endpoint lease required")
	}
	ctx, cancel := context.WithDeadline(ctx, lease.Expires)
	defer cancel()
	for _, ip := range lease.Addresses {
		c, e := (&net.Dialer{Timeout: 5 * time.Second}).DialContext(ctx, "tcp", net.JoinHostPort(ip, "443"))
		if e == nil {
			return c, nil
		}
	}
	return nil, errors.New("controlled tools endpoint unavailable")
}
