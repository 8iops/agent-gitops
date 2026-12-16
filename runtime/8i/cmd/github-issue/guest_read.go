package main

import (
	"bytes"
	"context"
	"encoding/json"
	"fmt"
	"io"
	"net"
	"net/http"
	"os"
	"regexp"
	"strconv"
	"syscall"
	"time"
)

const guestRepo = "/repos/8iops/agent-gitops"
const guestIssue = guestRepo + "/issues/999"
const guestPage = "https://github.com/8iops/agent-gitops/issues/999"
const guestDir = "/run/8i-github"
const guestSocket = guestDir + "/github-installation.sock"

var guestID = regexp.MustCompile("^[a-f0-9]{8}(-[a-f0-9]{4}){3}-[a-f0-9]{12}$")
var commentPath = regexp.MustCompile("^" + guestRepo + "/issues/comments/([1-9][0-9]{0,18})$")

type guestBinding struct {
	Agent        string `json:"agentRef"`
	Runtime      string `json:"runtimeUID"`
	Subject      string `json:"userId"`
	App          int64  `json:"appId"`
	Installation int64  `json:"installationId"`
}

type guestPolicy struct {
	Binding        guestBinding `json:"binding"`
	OrganizationID int64        `json:"organizationId"`
	RepositoryID   int64        `json:"repositoryId"`
	IssueID        int64        `json:"issueId"`
	Expires        time.Time    `json:"expiresAt"`
}

func (p guestPolicy) valid() bool {
	b := p.Binding
	id := map[string]int64{"town-test-host": 6221069, "town-test-courier": 6221064, "town-test-scout": 6221075}[b.Agent]
	return id > 0 && b.App == id && b.Installation > 0 && guestID.MatchString(b.Runtime) && guestID.MatchString(b.Subject) && p.OrganizationID > 0 && p.RepositoryID > 0 && p.IssueID > 0 && time.Now().Before(p.Expires)
}

func readGuestPolicy() (guestPolicy, error) {
	var p guestPolicy
	raw, e := privateFile(guestDir + "/policy.json")
	d := json.NewDecoder(bytes.NewReader(raw))
	d.DisallowUnknownFields()
	if e != nil || d.Decode(&p) != nil || d.Decode(new(any)) != io.EOF || !p.valid() {
		return guestPolicy{}, denied
	}
	return p, nil
}

type guestResource struct {
	ID     int64           `json:"id"`
	URL    string          `json:"html_url"`
	Parent string          `json:"issue_url,omitempty"`
	Number int             `json:"number,omitempty"`
	Title  string          `json:"title,omitempty"`
	Body   string          `json:"body"`
	PR     json.RawMessage `json:"pull_request,omitempty"`
}

type guestReader struct {
	github
	policy func() (guestPolicy, error)
	sign   func(int64) (string, error)
}

func (s guestReader) fetch(ctx context.Context, p guestPolicy, comment int64) (guestResource, error) {
	var empty guestResource
	b := p.Binding
	jwt, e := s.sign(b.App)
	if e != nil {
		return empty, denied
	}
	var inst installation
	expected := policy{Owner: "8iops", OrganizationID: p.OrganizationID, InstallationID: b.Installation}
	if s.call(ctx, jwt, guestRepo+"/installation", nil, &inst) != nil || !matchesInstallation(inst, expected, b.App, "read") {
		return empty, denied
	}
	var access struct {
		Token        string
		Permissions  map[string]string
		Repositories []struct{ ID int64 }
	}
	scope := map[string]any{"repository_ids": []int64{p.RepositoryID}, "permissions": map[string]string{"issues": "read"}}
	if s.call(ctx, jwt, fmt.Sprintf("/app/installations/%d/access_tokens", inst.ID), scope, &access) != nil || access.Token == "" {
		return empty, denied
	}
	defer s.revoke(access.Token)
	if len(access.Repositories) != 1 || access.Repositories[0].ID != p.RepositoryID || access.Permissions["issues"] != "read" {
		return empty, denied
	}
	for k, v := range access.Permissions {
		if (k != "issues" && k != "metadata") || v != "read" {
			return empty, denied
		}
	}
	var repo struct {
		ID       int64
		Owner    struct{ ID int64 }
		FullName string `json:"full_name"`
	}
	if s.call(ctx, access.Token, guestRepo, nil, &repo) != nil || repo.ID != p.RepositoryID || repo.Owner.ID != p.OrganizationID || repo.FullName != "8iops/agent-gitops" {
		return empty, denied
	}
	var item guestResource
	if s.call(ctx, access.Token, guestIssue, nil, &item) != nil || item.ID != p.IssueID || item.Number != 999 || item.URL != guestPage || item.PR != nil {
		return empty, denied
	}
	if comment != 0 {
		id := strconv.FormatInt(comment, 10)
		item = guestResource{}
		if s.call(ctx, access.Token, guestRepo+"/issues/comments/"+id, nil, &item) != nil || item.ID != comment || item.URL != guestPage+"#issuecomment-"+id || item.Parent != "https://api.github.com"+guestIssue {
			return empty, denied
		}
	}
	return item, nil
}

func (s guestReader) ServeHTTP(w http.ResponseWriter, r *http.Request) {
	w.Header().Set("Cache-Control", "no-store")
	if r.Method != "GET" || r.Host != "installation" || r.URL.IsAbs() || r.URL.RawPath != "" || r.URL.RawQuery != "" || r.ContentLength != 0 || r.Header.Get("Authorization") != "" || r.Header.Get("Cookie") != "" || r.Header.Get("Proxy-Authorization") != "" || r.Header.Get("X-RE8CH-Tenant") != "" {
		w.WriteHeader(403)
		return
	}
	var comment int64
	if r.URL.Path != guestIssue {
		m := commentPath.FindStringSubmatch(r.URL.Path)
		if m == nil {
			w.WriteHeader(403)
			return
		}
		n, e := strconv.ParseInt(m[1], 10, 64)
		if e != nil {
			w.WriteHeader(403)
			return
		}
		comment = n
	}
	p, e := s.policy()
	if e != nil || !p.valid() {
		w.WriteHeader(403)
		return
	}
	ctx, cancel := context.WithTimeout(r.Context(), 7*time.Second)
	defer cancel()
	result, e := s.fetch(ctx, p, comment)
	current, err := s.policy()
	if e != nil || err != nil || current != p || !current.valid() {
		w.WriteHeader(403)
		return
	}
	w.Header().Set("Content-Type", "application/json")
	json.NewEncoder(w).Encode(map[string]any{"binding": p.Binding, "resource": result})
}

func guestRead() error {
	info, e := os.Lstat(guestDir)
	if e != nil || os.Geteuid() != 65532 || info.Mode() != os.ModeDir|0700 || info.Sys().(*syscall.Stat_t).Uid != uint32(os.Geteuid()) {
		return denied
	}
	p, e := readGuestPolicy()
	if e != nil {
		return denied
	}
	// A new installation/guest requires a separate socket lifetime.
	policy := func() (guestPolicy, error) {
		active, e := readGuestPolicy()
		if e != nil || active.Binding != p.Binding || active.OrganizationID != p.OrganizationID || active.RepositoryID != p.RepositoryID || active.IssueID != p.IssueID {
			return guestPolicy{}, denied
		}
		return active, nil
	}
	signer := func(id int64) (string, error) {
		raw, e := privateFile(os.Getenv("EIGHTI_APP_SIGNING_FILE"))
		if e != nil {
			return "", denied
		}
		return signIssuer(raw, time.Now(), id)
	}
	g := github{&http.Client{Transport: &http.Transport{}, Timeout: 5 * time.Second, CheckRedirect: func(*http.Request, []*http.Request) error { return http.ErrUseLastResponse }}}
	syscall.Umask(0177)
	listener, e := net.Listen("unix", guestSocket)
	if e != nil {
		return denied
	}
	defer listener.Close()
	server := http.Server{Handler: guestReader{g, policy, signer}, ReadTimeout: 5 * time.Second, WriteTimeout: 15 * time.Second, IdleTimeout: 10 * time.Second}
	return server.Serve(listener)
}
