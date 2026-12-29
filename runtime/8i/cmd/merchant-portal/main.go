// merchant-portal is the authenticated control plane for a fixed set of
// merchant workspaces. Browser sessions and profile data stay in each pod.
package main

import (
	"context"
	"crypto/tls"
	"crypto/x509"
	"embed"
	"errors"
	"log"
	"net/http"
	"net/url"
	"os"
	"regexp"
	"strings"
	"sync"
	"time"

	eighti "github.com/8iops/agent-gitops/runtime/8i"
)

const (
	issuer       = "https://db-rw.re8ch.com/auth/v1"
	resolver     = "https://db-rw.re8ch.com/identity/rest/v1/rpc/my_tenant_runtime_contexts"
	resourcePath = "/.well-known/oauth-protected-resource/mcp"
)

var (
	clientPattern  = regexp.MustCompile("^[A-Za-z0-9_-]{1,128}$")
	subjectPattern = regexp.MustCompile("^[a-f0-9]{8}-[a-f0-9]{4}-[a-f0-9]{4}-[a-f0-9]{4}-[a-f0-9]{12}$")
	dnsLabel       = regexp.MustCompile("^[a-z][a-z0-9-]{0,61}[a-z0-9]$")
)

type config struct {
	origin, clientID, subject, namespace, accounts string
}
type portal struct {
	config
	auth           eighti.Authenticator
	identity       *http.Client
	recovery       map[string]*workspace
	recoveryLabels []string
	targets        map[string]*workspace
	pilot          *workspace
	codexOwner     *workspace
	labels         []string
	mu             sync.Mutex
	sessions       map[string]session
	batchSlots     chan struct{}
}

func (c config) valid() bool {
	u, err := url.Parse(c.origin)
	return err == nil && u.Scheme == "https" && u.Hostname() != "" && c.origin == "https://"+u.Host && clientPattern.MatchString(c.clientID) && subjectPattern.MatchString(c.subject) && c.subject != "00000000-0000-0000-0000-000000000000" && (c.namespace == "" || dnsLabel.MatchString(c.namespace))
}
func noRedirect(*http.Request, []*http.Request) error { return http.ErrUseLastResponse }

func newPortal(c config, auth eighti.Authenticator, transport func(string) http.RoundTripper) (*portal, error) {
	if !c.valid() || auth == nil {
		return nil, errors.New("invalid merchant identity or namespace")
	}
	p := &portal{config: c, batchSlots: make(chan struct{}, 3), auth: auth, targets: map[string]*workspace{}, sessions: map[string]session{},
		identity: &http.Client{Timeout: 10 * time.Second, CheckRedirect: noRedirect}}
	for _, entry := range strings.Split(c.accounts, ",") {
		label := entry
		namespace := c.namespace
		if parts := strings.Split(entry, ":"); len(parts) == 3 {
			label = parts[0] + ":" + parts[1]
			namespace = parts[2]
		}
		if !dnsLabel.MatchString(namespace) {
			return nil, errors.New("invalid workspace namespace")
		}
		platform, account, ok := strings.Cut(label, ":")
		if !ok || !platforms[platform] || !accountID.MatchString(account) || p.targets[label] != nil {
			return nil, errors.New("invalid or duplicate workspace")
		}
		name := "merchant-" + platform + "-" + account
		p.labels = append(p.labels, label)
		p.targets[label] = &workspace{control: &control{}, platform: platform, account: account,
			host:   "https://" + name + "." + namespace + ".svc.cluster.local:8787",
			client: &http.Client{Timeout: 23 * time.Second, Transport: transport(name + ".re8ch.com"), CheckRedirect: noRedirect}}
	}
	return p, nil
}

//go:embed index.html portal.js portal.css
var assets embed.FS

func (p *portal) handler() http.Handler {
	mux := http.NewServeMux()
	mux.HandleFunc("GET /livez", func(w http.ResponseWriter, _ *http.Request) { w.WriteHeader(204) })
	for path, kind := range map[string]string{"/index.html": "text/html", "/portal.css": "text/css", "/portal.js": "text/javascript"} {
		data, _ := assets.ReadFile(path[1:])
		route := path
		if route == "/index.html" {
			route = "/{$}"
		}
		mux.HandleFunc("GET "+route, func(w http.ResponseWriter, _ *http.Request) {
			w.Header().Set("Content-Type", kind+"; charset=utf-8")
			w.Write(data)
		})
	}
	mux.HandleFunc("GET /login/start", p.login)
	mux.HandleFunc("GET /login/callback", p.callback)
	mux.HandleFunc("POST /operator/{action}", p.operator)
	mux.HandleFunc("GET "+desktopPath, p.desktop)
	mux.HandleFunc("GET "+resourcePath, func(w http.ResponseWriter, _ *http.Request) {
		eighti.JSON(w, map[string]any{"resource": p.origin + "/mcp", "resource_name": "Merchant Portal", "authorization_servers": []string{issuer}, "bearer_methods_supported": []string{"header"}, "scopes_supported": []string{"openid", "profile"}})
	})
	mux.Handle("/mcp", p.agent())
	return http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		h := w.Header()
		h.Set("Cache-Control", "private, no-store")
		h.Set("Referrer-Policy", "no-referrer")
		h.Set("X-Content-Type-Options", "nosniff")
		h.Set("Content-Security-Policy", "default-src 'none'; script-src 'self'; style-src 'self'; connect-src 'self' wss://"+strings.TrimPrefix(p.origin, "https://")+"; img-src data: blob:; frame-ancestors 'none'; base-uri 'none'; form-action 'none'")
		if r.URL.Path != "/login/callback" && (r.URL.Path != desktopPath && r.URL.RawQuery != "" || r.URL.RawPath != "") {
			w.WriteHeader(400)
			return
		}
		mux.ServeHTTP(w, r)
	})
}

func main() {
	c := config{os.Getenv("MERCHANT_ORIGIN"), os.Getenv("MERCHANT_CLIENT_ID"), os.Getenv("MERCHANT_SUBJECT"), os.Getenv("MERCHANT_NAMESPACE"), os.Getenv("MERCHANT_ACCOUNTS")}
	ctx, cancel := context.WithTimeout(context.Background(), 15*time.Second)
	defer cancel()
	auth, err := eighti.NewOIDC(ctx, issuer, "authenticated", resolver)
	if err != nil {
		log.Fatal("identity authority unavailable")
	}
	clientCert, clientKey := os.Getenv("MERCHANT_CLIENT_CERT_FILE"), os.Getenv("MERCHANT_CLIENT_KEY_FILE")
	load := func(*tls.CertificateRequestInfo) (*tls.Certificate, error) {
		pair, err := tls.LoadX509KeyPair(clientCert, clientKey)
		if err != nil {
			return nil, err
		}
		leaf, err := x509.ParseCertificate(pair.Certificate[0])
		if err != nil || leaf.Subject.CommonName != "merchant-portal" {
			return nil, errors.New("incorrect client certificate")
		}
		return &pair, nil
	}
	if _, err := load(nil); err != nil {
		log.Fatal("workspace client certificate required")
	}
	var roots *x509.CertPool
	if file := os.Getenv("MERCHANT_CA_FILE"); file != "" {
		roots = x509.NewCertPool()
		pem, err := os.ReadFile(file)
		if err != nil || !roots.AppendCertsFromPEM(pem) {
			log.Fatal("invalid workspace CA")
		}
	}
	p, err := newPortal(c, auth, func(host string) http.RoundTripper {
		return &http.Transport{TLSClientConfig: &tls.Config{MinVersion: tls.VersionTLS12, ServerName: host, RootCAs: roots, GetClientCertificate: load}, TLSHandshakeTimeout: 5 * time.Second, IdleConnTimeout: 45 * time.Second, DisableCompression: true, MaxResponseHeaderBytes: 16384}
	})
	if err != nil {
		log.Fatal(err)
	}
	if mode := os.Getenv("MERCHANT_SHARED_PROFILE"); mode != "" {
		if mode != "a" || !p.shareAccountA() {
			log.Fatal("invalid shared merchant profile")
		}
	}
	if os.Getenv("MERCHANT_CODEX_OWNER") == "true" {
		p.enableCodexOwner()
	}
	if os.Getenv("MERCHANT_KUBEVIRT_PILOT") == "true" {
		if err := p.enablePilot(pilotMount); err != nil {
			log.Fatal("pilot console authority unavailable")
		}
	}
	server := &http.Server{Addr: ":8787", Handler: p.handler(), ReadTimeout: 10 * time.Second, ReadHeaderTimeout: 5 * time.Second, WriteTimeout: 35 * time.Second, IdleTimeout: 60 * time.Second, MaxHeaderBytes: 32768}
	if os.Getenv("MERCHANT_INTERNAL_HTTP") == "true" {
		if server.ListenAndServe() != nil {
			log.Fatal("portal server stopped")
		}
		return
	}
	cert, key := os.Getenv("TLS_CERT_FILE"), os.Getenv("TLS_KEY_FILE")
	reload := func(*tls.ClientHelloInfo) (*tls.Certificate, error) {
		v, err := tls.LoadX509KeyPair(cert, key)
		if err != nil {
			return nil, err
		}
		return &v, nil
	}
	if _, err := reload(nil); err != nil {
		log.Fatal("portal TLS mount required")
	}
	server.TLSConfig = &tls.Config{MinVersion: tls.VersionTLS12, GetCertificate: reload}
	if server.ListenAndServeTLS("", "") != nil {
		log.Fatal("portal server stopped")
	}
}
