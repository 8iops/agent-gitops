//go:build linux || darwin

package main

import (
	"bytes"
	"context"
	"encoding/json"
	"io"
	"net"
	"net/http"
	"net/url"
	"os"
	"path/filepath"
	"strings"
	"syscall"
	"time"
)

// Run in the trusted Identity provider only. Do not mount its credential
// into the event worker, the execution provider or any Cube.
type permitProvider struct {
	tenant, endpoint, file string
	client                 *http.Client
}

func (p permitProvider) credential() (string, error) {
	fd, err := syscall.Open(p.file, syscall.O_RDONLY|syscall.O_NOFOLLOW|syscall.O_NONBLOCK, 0)
	if err != nil {
		return "", denied
	}
	f := os.NewFile(uintptr(fd), p.file)
	defer f.Close()
	info, err := f.Stat()
	if err != nil || !info.Mode().IsRegular() || info.Mode().Perm()&0077 != 0 || info.Sys().(*syscall.Stat_t).Uid != uint32(os.Geteuid()) || info.Sys().(*syscall.Stat_t).Nlink != 1 {
		return "", denied
	}
	data, err := io.ReadAll(io.LimitReader(f, 16385))
	token := strings.TrimSpace(string(data))
	if err != nil || len(data) > 16384 || token == "" || strings.ContainsAny(token, " \r\n\t") {
		return "", denied
	}
	return token, nil
}

func (p permitProvider) verify(r *http.Request) ([]byte, bool) {
	if r.Method != "POST" || r.Host != "provider" || r.RequestURI != permitPath || r.Header.Get("Authorization") != "" {
		return nil, false
	}
	data, err := io.ReadAll(io.LimitReader(r.Body, 4097))
	var q query
	if err != nil || len(data) > 4096 || json.Unmarshal(data, &q) != nil || q.Tenant != p.tenant || q.ID == "" || q.Runtime == "" || q.Subject == "" || q.Sandbox == "" {
		return nil, false
	}
	data, _ = json.Marshal(q)
	req, err := http.NewRequestWithContext(r.Context(), "POST", p.endpoint, bytes.NewReader(data))
	if err != nil {
		return nil, false
	}
	token, err := p.credential()
	if err != nil {
		return nil, false
	}
	req.Header.Set("Content-Type", "application/json")
	req.Header.Set("Authorization", "Bearer "+token)
	res, err := p.client.Do(req)
	if err != nil {
		return nil, false
	}
	defer res.Body.Close()
	if res.StatusCode != 200 {
		return nil, false
	}
	data, err = io.ReadAll(io.LimitReader(res.Body, 4097))
	var grant permit
	if err != nil || len(data) > 4096 || json.Unmarshal(data, &grant) != nil || !grant.allows(q, grant.Expires) {
		return nil, false
	}
	data, _ = json.Marshal(grant)
	return data, true
}

func (p permitProvider) ServeHTTP(w http.ResponseWriter, r *http.Request) {
	w.Header().Set("Cache-Control", "no-store")
	data, ok := p.verify(r)
	if !ok {
		w.WriteHeader(403)
		return
	}
	w.Header().Set("Content-Type", "application/json")
	w.Write(data)
}

func permitService(ctx context.Context) error {
	socket := os.Getenv("EIGHTI_MANAGED_PERMIT_SOCKET")
	tenant := os.Getenv("EIGHTI_MANAGED_TENANT")
	file := os.Getenv("EIGHTI_PERMIT_CREDENTIAL_FILE")
	origin, err := url.Parse(os.Getenv("EIGHTI_PERMIT_ORIGIN"))
	if err != nil || origin.Scheme != "https" || origin.Hostname() == "" || origin.User != nil || origin.String() != "https://"+origin.Host ||
		!label.MatchString(tenant) || !filepath.IsAbs(file) || !filepath.IsAbs(socket) || filepath.Dir(file) == filepath.Dir(socket) ||
		!privateDir(filepath.Dir(socket)) || !privateDir(filepath.Dir(file)) {
		return badConfig
	}
	p := permitProvider{tenant, origin.String() + permitPath, file, &http.Client{
		Timeout: 3 * time.Second, Transport: &http.Transport{}, CheckRedirect: func(*http.Request, []*http.Request) error { return denied },
	}}
	if _, err = p.credential(); err != nil {
		return denied
	}
	syscall.Umask(0177)
	l, err := net.Listen("unix", socket)
	if err != nil {
		return denied
	}
	defer l.Close()
	if !privateSocket(socket) {
		return denied
	}
	s := http.Server{Handler: p, ReadTimeout: 4 * time.Second, WriteTimeout: 5 * time.Second, IdleTimeout: 5 * time.Second, MaxHeaderBytes: 8192}
	stop := context.AfterFunc(ctx, func() { s.Close() })
	defer stop()
	if err = s.Serve(l); err == http.ErrServerClosed {
		return nil
	}
	return err
}
