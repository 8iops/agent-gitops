package main

import (
	"context"
	"crypto/hmac"
	"crypto/sha256"
	"encoding/hex"
	"encoding/json"
	"fmt"
	"io"
	"net/http"
	"os"
	"path/filepath"
	"strings"
	"time"

	eighti "github.com/8iops/agent-gitops/runtime/8i"
)

// One approved action per policy. The webhook never supplies a credential,
// target URL, prompt, or reply text.
type binding struct {
	Policy         policy
	SenderID       int64
	Label, Comment string
}
type event struct {
	Action string
	Sender struct {
		ID   int64
		Type string
	}
	Installation, Organization struct{ ID int64 }
	Repository                 struct {
		ID       int64
		FullName string `json:"full_name"`
	}
	Label struct{ Name string }
	Issue issue
}

func (b binding) matches(e event) bool {
	p := b.Policy
	return e.Action == "labeled" && b.Label != "" && e.Label.Name == b.Label &&
		b.SenderID > 0 && e.Sender.Type == "User" && e.Sender.ID == b.SenderID &&
		e.Installation.ID == p.InstallationID && e.Organization.ID == p.OrganizationID &&
		e.Repository.ID == p.RepositoryID && e.Repository.FullName == p.Owner+"/"+p.Repo &&
		e.Issue.ID == p.IssueID && e.Issue.Number == p.Number && e.Issue.State == "open" && e.Issue.PullRequest == nil
}

func hook(secret []byte, b binding, run func(context.Context) error) http.HandlerFunc {
	return func(w http.ResponseWriter, r *http.Request) {
		if r.Method != "POST" || r.URL.Path != "/github/issues" {
			w.WriteHeader(404)
			return
		}
		raw, err := io.ReadAll(http.MaxBytesReader(w, r.Body, 2<<20))
		mac := hmac.New(sha256.New, secret)
		mac.Write(raw)
		sig := r.Header.Get("X-Hub-Signature-256")
		if err != nil || len(secret) < 32 || !hmac.Equal([]byte(sig), []byte("sha256="+hex.EncodeToString(mac.Sum(nil)))) {
			w.WriteHeader(403)
			return
		}
		var e event
		if r.Header.Get("X-GitHub-Event") != "issues" || json.Unmarshal(raw, &e) != nil || !b.matches(e) {
			w.WriteHeader(204)
			return
		}
		ctx, cancel := context.WithTimeout(r.Context(), 9*time.Second)
		defer cancel()
		if run(ctx) != nil {
			w.WriteHeader(503)
			return
		}
		w.WriteHeader(204)
	}
}

// Shared durable directory across replicas. An ambiguous POST remains claimed
// for reconciliation even on timeout. Delivery IDs are unsigned.
func claim(dir string, p policy) (*os.File, error) {
	if !filepath.IsAbs(dir) {
		return nil, denied
	}
	name := fmt.Sprintf("%d-%d-%d-%s", p.InstallationID, p.RepositoryID, p.IssueID, p.CommentSHA256)
	return os.OpenFile(filepath.Join(dir, name), os.O_WRONLY|os.O_CREATE|os.O_EXCL, 0600)
}

func serve() error {
	data, err := privateFile(os.Getenv("EIGHTI_HOOK_BINDING"))
	var b binding
	if err != nil || json.Unmarshal(data, &b) != nil || strings.TrimSpace(b.Comment) == "" || b.SenderID <= 0 || b.Label == "" {
		return denied
	}
	secret, err := privateFile(os.Getenv("EIGHTI_HOOK_SECRET_FILE"))
	if err != nil || len(secret) < 32 {
		return denied
	}
	auth, err := eighti.NewOIDC(context.Background(), os.Getenv("EIGHTI_OIDC_ISSUER"), os.Getenv("EIGHTI_OIDC_AUDIENCE"), os.Getenv("EIGHTI_WORKLOAD_RESOLVER"))
	if err != nil {
		return denied
	}
	switch os.Getenv("EIGHTI_WORKLOAD_RESOLVER_FORMAT") {
	case "principal":
		auth.IdentityRPC = false
	case "biziops":
	// NewOIDC requires exactly one active organization for this workload.
	default:
		return denied
	}
	g := github{&http.Client{Timeout: 5 * time.Second, CheckRedirect: func(*http.Request, []*http.Request) error { return http.ErrUseLastResponse }}}
	handler := hook(secret, b, func(ctx context.Context) error {
		token, err := privateFile(os.Getenv("EIGHTI_WORKLOAD_TOKEN_FILE"))
		if err != nil || len(token) == 0 {
			return denied
		}
		var ledger *os.File
		defer func() {
			if ledger != nil {
				ledger.Close()
			}
		}()
		result, err := g.runGuarded(ctx, auth, strings.TrimSpace(string(token)), b.Policy, b.Comment, func() (string, error) {
			key, err := privateFile(os.Getenv("EIGHTI_APP_SIGNING_FILE"))
			if err != nil {
				return "", denied
			}
			return sign(key, time.Now(), b.Policy.App)
		}, func(current issue) error {
			active := false
			for _, label := range current.Labels {
				if label.Name == b.Label {
					active = true
				}
			}
			if !active {
				return denied
			}
			var err error
			ledger, err = claim(os.Getenv("EIGHTI_RECEIPT_DIR"), b.Policy)
			return err
		})
		if err != nil {
			return denied
		}
		if json.NewEncoder(ledger).Encode(map[string]any{"actor": result.Actor, "comment": result.CommentID, "issue": result.Issue.ID}) != nil {
			return denied
		}
		return ledger.Sync()
	})
	s := http.Server{Addr: ":8081", Handler: handler, ReadTimeout: 5 * time.Second, WriteTimeout: 15 * time.Second, IdleTimeout: 30 * time.Second}
	return s.ListenAndServe()
}
