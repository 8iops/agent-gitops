//go:build linux || darwin

// Private worker listener. This command never starts the public 8i mux.
package main

import (
	"context"
	"errors"
	eighti "github.com/8iops/agent-gitops/runtime/8i"
	"log"
	"net"
	"net/http"
	"os"
	"os/signal"
	"path/filepath"
	"regexp"
	"strings"
	"syscall"
	"time"
)

type config struct{ issuer, audience, resolver, tenant, namespace, state, listen, provider, permit string }

var label = regexp.MustCompile("^[a-z0-9]([-a-z0-9]{0,61}[a-z0-9])?$")
var badConfig = errors.New("invalid managed event configuration")

func load(get func(string) string) (config, error) {
	env := func(name string) string { return get("EIGHTI_MANAGED_" + name) }
	c := config{env("ISSUER"), env("AUDIENCE"), env("RESOLVER"), env("TENANT"), env("NAMESPACE"), env("STATE"), env("LISTEN"), env("PROVIDER"), env("PERMIT_SOCKET")}
	if env("ENABLED") != "true" || !label.MatchString(c.namespace) || !label.MatchString(c.tenant) || c.issuer == "" || c.resolver == "" || c.audience != "eighti-managed-event" {
		return config{}, badConfig
	}
	for _, p := range []string{c.state, c.listen, c.provider} {
		if !filepath.IsAbs(p) || filepath.Clean(p) != p || p == "/" {
			return config{}, badConfig
		}
	}
	if c.permit != "" && (!filepath.IsAbs(c.permit) || filepath.Clean(c.permit) != c.permit || filepath.Dir(c.permit) == filepath.Dir(c.provider) || filepath.Dir(c.permit) == filepath.Dir(c.listen) || filepath.Dir(c.permit) == c.state) {
		return config{}, badConfig
	}
	if c.listen == c.provider || filepath.Dir(c.listen) == filepath.Dir(c.provider) || filepath.Dir(c.listen) == c.state || filepath.Dir(c.provider) == c.state {
		return config{}, badConfig
	}
	return c, nil
}

type workloads struct {
	verifier eighti.Authenticator
	cfg      config
}

func (w workloads) Authenticate(ctx context.Context, token string) (eighti.Principal, error) {
	p, err := w.verifier.Authenticate(ctx, token)
	name, ok := strings.CutPrefix(p.Subject, "system:serviceaccount:"+w.cfg.namespace+":")
	if err != nil || !ok || !label.MatchString(name) || p.Role != "operator" || p.Organization != w.cfg.tenant {
		return eighti.Principal{}, errors.New("workload required")
	}
	return p, nil
}

func privateDir(path string) bool {
	info, err := os.Lstat(path)
	return err == nil && info.IsDir() && info.Mode().Perm() == 0700 && info.Sys().(*syscall.Stat_t).Uid == uint32(os.Geteuid())
}

func serve(ctx context.Context, c config, auth eighti.Authenticator) error {
	if !privateDir(filepath.Dir(c.listen)) || !privateDir(filepath.Dir(c.provider)) {
		return badConfig
	}
	info, err := os.Lstat(c.provider)
	if err != nil || info.Mode()&os.ModeSocket == 0 || info.Mode().Perm()&0077 != 0 || info.Sys().(*syscall.Stat_t).Uid != uint32(os.Geteuid()) {
		return badConfig
	}
	b, err := eighti.NewLocalManagedBackend(c.state, c.provider)
	if err != nil {
		return err
	}
	ln, err := net.Listen("unix", c.listen)
	if err != nil {
		return err
	}
	defer ln.Close()
	if err = os.Chmod(c.listen, 0600); err != nil {
		return err
	}
	var backend eighti.ManagedBackend = b
	if c.permit != "" {
		if !privateDir(filepath.Dir(c.permit)) || !privateSocket(c.permit) {
			return badConfig
		}
		backend = guardedBackend{b, c.permit}
	}
	s := http.Server{Handler: eighti.ManagedEventHandler(workloads{auth, c}, backend), ReadHeaderTimeout: 5 * time.Second, ReadTimeout: 10 * time.Second, WriteTimeout: 190 * time.Second, IdleTimeout: 30 * time.Second, MaxHeaderBytes: 32768, BaseContext: func(net.Listener) context.Context { return ctx }}
	stop := context.AfterFunc(ctx, func() { s.Close() })
	defer stop()
	err = s.Serve(ln)
	if errors.Is(err, http.ErrServerClosed) {
		return nil
	}
	return err
}
func run(ctx context.Context) error {
	if len(os.Args) == 2 && os.Args[1] == "permit-provider" {
		return permitService(ctx)
	}
	if len(os.Args) == 2 && os.Args[1] == "tenant-worker" {
		if os.Getenv("EIGHTI_MANAGED_PERMIT_SOCKET") == "" {
			return badConfig
		}
	} else if len(os.Args) != 1 {
		return badConfig
	}
	c, err := load(os.Getenv)
	if err != nil {
		return err
	}
	auth, err := eighti.NewOIDC(ctx, c.issuer, c.audience, c.resolver)
	if err != nil {
		return errors.New("workload OIDC unavailable")
	}
	return serve(ctx, c, auth)
}
func main() {
	if len(os.Args) == 2 {
		switch os.Args[1] {
		case "--check-recovery", "--check-restart", "--check-admin-recovery", "--check-admin-restart":
			os.Exit(checkRecovery(os.Stdin, os.Stdout, time.Now(), os.Args[1]))
		}
	}
	ctx, stop := signal.NotifyContext(context.Background(), syscall.SIGTERM, os.Interrupt)
	defer stop()
	if err := run(ctx); err != nil {
		log.Fatal(err)
	}
}
