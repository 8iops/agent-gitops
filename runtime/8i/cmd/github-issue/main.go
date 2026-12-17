// github-issue runs in the trusted 8i worker, outside the agent sandbox.
package main

import (
	"bytes"
	"context"
	"crypto"
	"crypto/rand"
	"crypto/rsa"
	"crypto/sha256"
	"crypto/x509"
	"encoding/base64"
	"encoding/json"
	"encoding/pem"
	"errors"
	"fmt"
	"io"
	"net/http"
	"os"
	"regexp"
	"strings"
	"syscall"
	"time"

	eighti "github.com/8iops/agent-gitops/runtime/8i"
)

const appID = 6194883
const bot = "8i-agent[bot]"

// Only the protected binding selects an actor. Installer credentials are never valid here.
func actor(slug string) (int64, string) {
	switch slug {
	case "", "8i-agent":
		return appID, bot
	case "8i-pulsar", "pulsar-of-8i":
		return 6197629, "pulsar-of-8i[bot]"
	case "8i-redshift", "redshift-of-8i":
		return 6197635, "redshift-of-8i[bot]"
	default:
		return 0, ""
	}
}

type policy struct {
	App                                                           string
	Tenant, Subject, Owner, Repo                                  string
	OrganizationID, InstallationID, RepositoryID, IssueID, Number int64
	CommentSHA256                                                 string
}
type installation struct {
	ID      int64
	AppID   int64 `json:"app_id"`
	Account struct {
		ID          int64
		Login, Type string
	}
	SuspendedAt *string `json:"suspended_at"`
	Selection   string  `json:"repository_selection"`
	Permissions map[string]string
}
type issue struct {
	ID, Number   int64
	Title, State string
	Labels       []struct{ Name string }
	PullRequest  json.RawMessage `json:"pull_request"`
}
type receipt struct {
	Issue     issue
	CommentID int64
	Actor     string
}

var denied = errors.New("identity, policy or installation denied")

func privateFile(path string) ([]byte, error) {
	return boundedPrivateFile(path, 32768)
}
func boundedPrivateFile(path string, limit int64) ([]byte, error) {
	fd, e := syscall.Open(path, syscall.O_RDONLY|syscall.O_NOFOLLOW|syscall.O_NONBLOCK, 0)
	if e != nil {
		return nil, errors.New("worker custody unavailable")
	}
	f := os.NewFile(uintptr(fd), path)
	defer f.Close()
	info, e := f.Stat()
	if e != nil || !info.Mode().IsRegular() || info.Mode().Perm()&0077 != 0 || info.Size() > limit {
		return nil, denied
	}
	owner, ok := info.Sys().(*syscall.Stat_t)
	if !ok || owner.Uid != uint32(os.Geteuid()) {
		return nil, denied
	}
	data, err := io.ReadAll(io.LimitReader(f, limit+1))
	if err != nil || int64(len(data)) > limit {
		return nil, denied
	}
	return data, nil
}
func sign(raw []byte, now time.Time, slug string) (string, error) {
	issuer, _ := actor(slug)
	if issuer == 0 {
		return "", denied
	}
	return signIssuer(raw, now, issuer)
}

func signIssuer(raw []byte, now time.Time, issuer int64) (string, error) {
	block, _ := pem.Decode(raw)
	if block == nil {
		return "", denied
	}
	key, err := x509.ParsePKCS1PrivateKey(block.Bytes)
	if err != nil {
		k, e := x509.ParsePKCS8PrivateKey(block.Bytes)
		if e != nil {
			return "", denied
		}
		key, _ = k.(*rsa.PrivateKey)
	}
	if key == nil || key.N.BitLen() < 2048 {
		return "", denied
	}
	enc := base64.RawURLEncoding.EncodeToString
	claims, _ := json.Marshal(map[string]int64{"iss": issuer, "iat": now.Unix() - 60, "exp": now.Unix() + 240})
	msg := enc([]byte(`{"alg":"RS256","typ":"JWT"}`)) + "." + enc(claims)
	sum := sha256.Sum256([]byte(msg))
	signature, e := rsa.SignPKCS1v15(rand.Reader, key, crypto.SHA256, sum[:])
	if e != nil {
		return "", denied
	}
	return msg + "." + enc(signature), nil
}

type github struct{ client *http.Client }

func (g github) call(ctx context.Context, credential, path string, input, out any) error {
	method := http.MethodGet
	var body io.Reader
	if input != nil {
		method = http.MethodPost
		b, e := json.Marshal(input)
		if e != nil {
			return denied
		}
		body = bytes.NewReader(b)
	}
	req, e := http.NewRequestWithContext(ctx, method, "https://api.github.com"+path, body)
	if e != nil {
		return denied
	}
	req.Header.Set("Authorization", "Bearer "+credential)
	req.Header.Set("Accept", "application/vnd.github+json")
	req.Header.Set("Content-Type", "application/json")
	res, e := g.client.Do(req)
	if e != nil {
		return errors.New("GitHub transport failed")
	}
	defer res.Body.Close()
	if res.StatusCode < 200 || res.StatusCode >= 300 {
		return fmt.Errorf("GitHub %s %s HTTP %d", method, path, res.StatusCode)
	}
	if out == nil {
		return nil
	}
	if json.NewDecoder(io.LimitReader(res.Body, 1<<20)).Decode(out) != nil {
		return errors.New("invalid GitHub response")
	}
	return nil
}
func (p policy) check(user eighti.Principal, comment string) error {
	if p.Subject == "" || user.Subject != p.Subject || p.Tenant == "" || p.Tenant != user.Organization {
		return denied
	}
	if user.Role != "admin" && user.Role != "operator" && user.Role != "viewer" {
		return denied
	}
	if p.OrganizationID <= 0 || p.InstallationID <= 0 || p.RepositoryID <= 0 || p.Number <= 0 || p.IssueID <= 0 {
		return denied
	}
	for _, v := range []string{p.Owner, p.Repo} {
		if !regexp.MustCompile(`^[A-Za-z0-9_-][A-Za-z0-9_.-]*$`).MatchString(v) {
			return denied
		}
	}
	if comment != "" && (user.Role == "viewer" || len(comment) > 4096 || p.CommentSHA256 != fmt.Sprintf("%x", sha256.Sum256([]byte(comment)))) {
		return denied
	}
	return nil
}
func (g github) run(ctx context.Context, auth eighti.Authenticator, bearer string, p policy, comment string, signer func() (string, error)) (receipt, error) {
	return g.runGuarded(ctx, auth, bearer, p, comment, signer, func(issue) error { return nil })
}
func (g github) runGuarded(ctx context.Context, auth eighti.Authenticator, bearer string, p policy, comment string, signer func() (string, error), beforeWrite func(issue) error) (receipt, error) {
	issuer, expectedBot := actor(p.App)
	return g.runActor(ctx, auth, bearer, p, comment, signer, beforeWrite, issuer, expectedBot)
}

func (g github) runActor(ctx context.Context, auth eighti.Authenticator, bearer string, p policy, comment string, signer func() (string, error), beforeWrite func(issue) error, issuer int64, expectedBot string) (receipt, error) {
	var result receipt
	if issuer == 0 {
		return result, denied
	}
	authorize := func() error {
		user, e := auth.Authenticate(ctx, bearer)
		if e != nil {
			return denied
		}
		return p.check(user, comment)
	}
	if e := authorize(); e != nil {
		return result, e
	}
	jwt, e := signer()
	if e != nil {
		return result, e
	}
	repo := "/repos/" + p.Owner + "/" + p.Repo
	var inst installation
	if e = g.call(ctx, jwt, repo+"/installation", nil, &inst); e != nil {
		return result, e
	}
	perm := "read"
	if comment != "" {
		perm = "write"
	}
	if !matchesInstallation(inst, p, issuer, perm) {
		return result, denied
	}
	var access struct {
		Token       string
		Permissions map[string]string
	}
	scope := map[string]any{"repository_ids": []int64{p.RepositoryID}, "permissions": map[string]string{"issues": perm}}
	if e = g.call(ctx, jwt, fmt.Sprintf("/app/installations/%d/access_tokens", inst.ID), scope, &access); e != nil {
		return result, e
	}
	if access.Token == "" {
		return result, denied
	}
	defer g.revoke(access.Token)
	if access.Permissions["issues"] != perm {
		return result, denied
	}
	var meta struct {
		ID    int64
		Owner struct{ ID int64 }
	}
	if e = g.call(ctx, access.Token, repo, nil, &meta); e != nil {
		return result, e
	}
	if meta.ID != p.RepositoryID || meta.Owner.ID != p.OrganizationID {
		return result, denied
	}
	path := fmt.Sprintf("%s/issues/%d", repo, p.Number)
	var actual issue
	if e = g.call(ctx, access.Token, path, nil, &actual); e != nil {
		return result, e
	}
	if actual.ID != p.IssueID || actual.Number != p.Number || actual.PullRequest != nil {
		return result, denied
	}
	result.Issue = actual
	if comment == "" {
		return result, nil
	}
	if actual.State != "open" || authorize() != nil || beforeWrite(actual) != nil {
		return result, denied
	}
	var reply struct {
		ID   int64
		User struct{ Login string }
		Body string
	}
	if e = g.call(ctx, access.Token, path+"/comments", map[string]string{"body": comment}, &reply); e != nil {
		return result, e
	}
	if reply.ID <= 0 || reply.User.Login != expectedBot || reply.Body != comment {
		return result, errors.New("comment unverified; check before retry")
	}
	result.Actor = reply.User.Login
	result.CommentID = reply.ID
	return result, nil
}
func matchesInstallation(inst installation, p policy, issuer int64, perm string) bool {
	return !(inst.ID != p.InstallationID || inst.AppID != issuer || inst.Account.Type != "Organization" || inst.Account.ID != p.OrganizationID || !strings.EqualFold(inst.Account.Login, p.Owner) || inst.SuspendedAt != nil || inst.Selection != "selected" ||
		(inst.Permissions["issues"] != perm && inst.Permissions["issues"] != "write"))
}

func (g github) revoke(token string) {
	cleanup, cancel := context.WithTimeout(context.Background(), 5*time.Second)
	defer cancel()
	req, _ := http.NewRequestWithContext(cleanup, "DELETE", "https://api.github.com/installation/token", nil)
	req.Header.Set("Authorization", "Bearer "+token)
	res, err := g.client.Do(req)
	if err == nil {
		res.Body.Close()
	}
	if err != nil || res.StatusCode != 204 {
		fmt.Fprintln(os.Stderr, "installation token revocation unconfirmed")
	}
}

func execute() error {
	if len(os.Args) == 2 && os.Args[1] == "guest-read" {
		return guestRead()
	}
	if len(os.Args) == 2 && os.Args[1] == "serve" {
		return serve()
	}
	ctx, cancel := context.WithTimeout(context.Background(), 45*time.Second)
	defer cancel()
	raw, e := privateFile(os.Getenv("EIGHTI_ISSUE_POLICY"))
	if e != nil {
		return e
	}
	var p policy
	var approval roleApproval
	var target any = &p
	role := len(os.Args) == 2 && os.Args[1] == "role-reply"
	if role {
		target = &approval
	}
	d := json.NewDecoder(bytes.NewReader(raw))
	d.DisallowUnknownFields()
	if d.Decode(target) != nil || d.Decode(new(any)) != io.EOF {
		return denied
	}
	auth, e := eighti.NewOIDC(ctx, os.Getenv("EIGHTI_OIDC_ISSUER"), os.Getenv("EIGHTI_OIDC_AUDIENCE"), os.Getenv("EIGHTI_ORGANIZATION_RESOLVER"))
	if e != nil {
		return errors.New("OIDC discovery failed")
	}
	var in struct{ Bearer, Comment string }
	if json.NewDecoder(io.LimitReader(os.Stdin, 65536)).Decode(&in) != nil || in.Bearer == "" {
		return denied
	}
	g := github{&http.Client{Timeout: 10 * time.Second, CheckRedirect: func(*http.Request, []*http.Request) error { return http.ErrUseLastResponse }}}
	if role {
		if in.Comment != "" {
			return denied
		}
		return g.reply(ctx, auth, in.Bearer, approval)
	}
	receipt, e := g.run(ctx, auth, in.Bearer, p, in.Comment, func() (string, error) {
		key, e := privateFile(os.Getenv("EIGHTI_APP_SIGNING_FILE"))
		if e != nil {
			return "", e
		}
		return sign(key, time.Now(), p.App)
	})
	if e != nil {
		return e
	}
	return json.NewEncoder(os.Stdout).Encode(receipt)
}
func main() {
	if e := execute(); e != nil {
		fmt.Fprintln(os.Stderr, e)
		os.Exit(1)
	}
}
