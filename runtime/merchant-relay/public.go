package main

import (
	"encoding/json"
	"io"
	"net/http"
	"net/netip"
	"net/url"
	"regexp"
	"strings"
	"time"
)

var label = regexp.MustCompile("^[a-zA-Z0-9]([a-zA-Z0-9-]{0,61}[a-zA-Z0-9])?$")

func webName(host string) bool {
	if len(host) > 253 {
		return false
	}
	parts := strings.Split(host, ".")
	if len(parts) < 2 {
		return false
	}
	for _, p := range parts {
		if !label.MatchString(p) {
			return false
		}
	}
	switch strings.ToLower(parts[len(parts)-1]) {
	case "local", "internal", "localhost", "lan", "home", "arpa", "svc", "invalid", "test", "onion":
		return false
	}
	return strings.ContainsAny(parts[len(parts)-1], "abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ")
}

var special = []netip.Prefix{
	netip.MustParsePrefix("0.0.0.0/8"), netip.MustParsePrefix("100.64.0.0/10"), netip.MustParsePrefix("192.0.0.0/24"), netip.MustParsePrefix("192.0.2.0/24"), netip.MustParsePrefix("192.88.99.0/24"), netip.MustParsePrefix("198.18.0.0/15"), netip.MustParsePrefix("198.51.100.0/24"), netip.MustParsePrefix("203.0.113.0/24"), netip.MustParsePrefix("240.0.0.0/4"),
}

func public(ip netip.Addr) bool {
	if !ip.Is4() || !ip.IsGlobalUnicast() || ip.IsPrivate() {
		return false
	}
	for _, p := range special {
		if p.Contains(ip) {
			return false
		}
	}
	return true
}

var dnsClient = &http.Client{Timeout: 5 * time.Second, CheckRedirect: func(*http.Request, []*http.Request) error { return http.ErrUseLastResponse }, Transport: &http.Transport{Proxy: http.ProxyURL(&url.URL{Scheme: "http", Host: upstream}), ForceAttemptHTTP2: true, IdleConnTimeout: 60 * time.Second, MaxConnsPerHost: 16}}

func resolve(host string) (string, error) {
	if !webName(host) {
		return "", denied
	}
	resp, err := dnsClient.Get("https://dns.google/resolve?type=A&name=" + url.QueryEscape(host))
	if err != nil {
		return "", err
	}
	defer resp.Body.Close()
	if resp.StatusCode != 200 {
		return "", denied
	}
	return answer(resp.Body)
}

// Pass only the checked literal address upstream. Never re-resolve the name.
func answer(r io.Reader) (string, error) {
	var msg struct {
		Status int
		Answer []struct {
			Type int
			Data string
		}
	}
	if json.NewDecoder(io.LimitReader(r, 65536)).Decode(&msg) != nil || msg.Status != 0 {
		return "", denied
	}
	var first string
	for _, rr := range msg.Answer {
		if rr.Type != 1 {
			continue
		}
		ip, err := netip.ParseAddr(rr.Data)
		if err != nil || !public(ip) {
			return "", denied
		}
		if first == "" {
			first = ip.String()
		}
	}
	if first == "" {
		return "", denied
	}
	return first, nil
}
