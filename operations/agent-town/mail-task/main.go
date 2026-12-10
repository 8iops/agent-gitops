// Agent mail tasks execute inside the mailbox owner's existing guest custody.
package main

import (
	"bytes"
	"context"
	"crypto/sha256"
	"crypto/tls"
	"encoding/hex"
	"encoding/json"
	"errors"
	"fmt"
	"io"
	"net"
	"net/http"
	"os"
	"path/filepath"
	"regexp"
	"strings"
	"syscall"
	"time"
)

const origin = "https://id.re8ch.com"
const base = "/root/.re8ch"

var peers = map[string]bool{"aurora": true, "eclipse": true, "magnetar": true, "nebula": true, "pulsar": true, "quasar": true, "redshift": true, "solaris": true, "supernova": true, "zenith": true}

type Credential struct{ Origin, Username, Password string }
type Endpoint struct {
	Hostname  string    `json:"hostname"`
	Port      int       `json:"port"`
	Addresses []string  `json:"addresses"`
	ExpiresAt time.Time `json:"expiresAt"`
}
type Task struct {
	Agent            string   `json:"agent"`
	TaskRef          string   `json:"taskRef"`
	To               []string `json:"to"`
	Subject          string   `json:"subject"`
	Text             string   `json:"text"`
	ReceiveMessageID string   `json:"receiveMessageId,omitempty"`
	Sender           string   `json:"sender,omitempty"`
}
type Receipt struct {
	TaskRef      string `json:"taskRef"`
	Agent        string `json:"agent"`
	MessageID    string `json:"messageId"`
	EmailID      string `json:"emailId,omitempty"`
	SubmissionID string `json:"submissionId,omitempty"`
	State        string `json:"state"`
	Delivered    int    `json:"delivered"`
	Recipients   int    `json:"recipients"`
	ContentHash  string `json:"contentHash"`
}
type client struct {
	http         *http.Client
	credential   Credential
	api, account string
}

func privateJSON(path string, v any) error {
	fd, e := syscall.Open(path, syscall.O_RDONLY|syscall.O_NOFOLLOW|syscall.O_CLOEXEC, 0)
	if e != nil {
		return errors.New("private custody unavailable")
	}
	f := os.NewFile(uintptr(fd), path)
	defer f.Close()
	s, e := f.Stat()
	if e != nil || !s.Mode().IsRegular() || s.Mode().Perm() != 0600 {
		return errors.New("private custody permissions rejected")
	}
	st, ok := s.Sys().(*syscall.Stat_t)
	if !ok || int(st.Uid) != os.Geteuid() {
		return errors.New("private custody owner rejected")
	}
	return json.NewDecoder(io.LimitReader(f, 65537)).Decode(v)
}
func validTask(t Task) error {
	if !peers[t.Agent] || len(t.TaskRef) < 8 || len(t.TaskRef) > 128 || len(t.Subject) < 1 || len(t.Subject) > 180 || len(t.Text) < 1 || len(t.Text) > 32000 || len(t.To) < 1 || len(t.To) > 10 {
		return errors.New("bounded task rejected")
	}
	seen := map[string]bool{}
	for _, a := range t.To {
		name := strings.TrimSuffix(a, "@re8ch.com")
		if a != name+"@re8ch.com" || (!peers[name] && name != "harry") || seen[a] || name == t.Agent {
			return errors.New("recipient rejected")
		}
		seen[a] = true
	}
	return nil
}
func transport(e Endpoint, now time.Time) (*http.Client, error) {
	if e.Hostname != "id.re8ch.com" || e.Port != 443 || len(e.Addresses) < 1 || len(e.Addresses) > 4 || !e.ExpiresAt.After(now) || e.ExpiresAt.Sub(now) > 120*time.Second {
		return nil, errors.New("fresh exact JMAP resolution required")
	}
	for _, a := range e.Addresses {
		ip := net.ParseIP(a)
		if ip == nil || ip.To4() == nil || !ip.IsGlobalUnicast() || ip.IsPrivate() || ip.IsLoopback() || ip.IsLinkLocalUnicast() {
			return nil, errors.New("public JMAP address required")
		}
		for _, cidr := range []string{"0.0.0.0/8", "100.64.0.0/10", "192.0.0.0/24", "192.0.2.0/24", "192.88.99.0/24", "198.18.0.0/15", "198.51.100.0/24", "203.0.113.0/24", "240.0.0.0/4"} {
			_, block, _ := net.ParseCIDR(cidr)
			if block.Contains(ip) {
				return nil, errors.New("public JMAP address required")
			}
		}
	}
	tr := &http.Transport{Proxy: nil, TLSClientConfig: &tls.Config{MinVersion: tls.VersionTLS12, ServerName: e.Hostname}, DialContext: func(ctx context.Context, network, address string) (net.Conn, error) {
		if address != "id.re8ch.com:443" || !time.Now().Before(e.ExpiresAt) {
			return nil, errors.New("bounded dial rejected")
		}
		var last error
		for _, ip := range e.Addresses {
			c, err := (&net.Dialer{Timeout: 5 * time.Second}).DialContext(ctx, network, net.JoinHostPort(ip, "443"))
			if err == nil {
				return c, nil
			}
			last = err
		}
		return nil, last
	}}
	return &http.Client{Transport: tr, Timeout: 20 * time.Second, CheckRedirect: func(*http.Request, []*http.Request) error { return errors.New("redirect rejected") }}, nil
}
func (c *client) request(method, path string, body any) (map[string]any, error) {
	if path != origin+"/jmap/session" && path != c.api {
		return nil, errors.New("JMAP origin rejected")
	}
	var b io.Reader
	if body != nil {
		raw, _ := json.Marshal(body)
		b = bytes.NewReader(raw)
	}
	req, e := http.NewRequest(method, path, b)
	if e != nil {
		return nil, e
	}
	req.SetBasicAuth(c.credential.Username, c.credential.Password)
	req.Header.Set("Content-Type", "application/json")
	r, e := c.http.Do(req)
	if e != nil {
		return nil, errors.New("JMAP transport failed")
	}
	defer r.Body.Close()
	if r.StatusCode != 200 {
		return nil, fmt.Errorf("JMAP HTTP %d", r.StatusCode)
	}
	var out map[string]any
	e = json.NewDecoder(io.LimitReader(r.Body, 2<<20)).Decode(&out)
	return out, e
}
func (c *client) connect() error {
	d, e := c.request("GET", origin+"/jmap/session", nil)
	if e != nil {
		return e
	}
	api, _ := d["apiUrl"].(string)
	if api != origin+"/jmap" && api != origin+"/jmap/" {
		return errors.New("JMAP API origin rejected")
	}
	p, _ := d["primaryAccounts"].(map[string]any)
	a, _ := p["urn:ietf:params:jmap:mail"].(string)
	if a == "" {
		return errors.New("mail account unavailable")
	}
	c.api, c.account = api, a
	return nil
}
func (c *client) call(method string, args map[string]any) (map[string]any, error) {
	args["accountId"] = c.account
	d, e := c.request("POST", c.api, map[string]any{"using": []string{"urn:ietf:params:jmap:core", "urn:ietf:params:jmap:mail", "urn:ietf:params:jmap:submission"}, "methodCalls": [][]any{{method, args, "task"}}})
	if e != nil {
		return nil, e
	}
	rows, _ := d["methodResponses"].([]any)
	if len(rows) != 1 {
		return nil, errors.New("JMAP response rejected")
	}
	r, _ := rows[0].([]any)
	if len(r) != 3 || r[0] != method {
		return nil, errors.New("JMAP method rejected")
	}
	v, _ := r[1].(map[string]any)
	for _, k := range []string{"notCreated", "notUpdated"} {
		if m, ok := v[k].(map[string]any); ok && len(m) > 0 {
			return nil, errors.New("JMAP object rejected")
		}
	}
	return v, nil
}
func ids(v map[string]any) []string {
	out := []string{}
	a, _ := v["ids"].([]any)
	for _, x := range a {
		if s, ok := x.(string); ok {
			out = append(out, s)
		}
	}
	return out
}
func list(v map[string]any) []map[string]any {
	out := []map[string]any{}
	a, _ := v["list"].([]any)
	for _, x := range a {
		if s, ok := x.(map[string]any); ok {
			out = append(out, s)
		}
	}
	return out
}
func created(v map[string]any, key string) (string, error) {
	m, _ := v["created"].(map[string]any)
	x, _ := m[key].(map[string]any)
	s, _ := x["id"].(string)
	if s == "" {
		return "", errors.New("created ID unavailable")
	}
	return s, nil
}
func save(path string, r Receipt) error {
	raw, _ := json.Marshal(r)
	f, e := os.OpenFile(path+".pending", os.O_WRONLY|os.O_CREATE|os.O_TRUNC|syscall.O_NOFOLLOW, 0600)
	if e != nil {
		return e
	}
	if _, e = f.Write(raw); e != nil {
		f.Close()
		return e
	}
	if e = f.Sync(); e != nil {
		f.Close()
		return e
	}
	f.Close()
	if e = os.Rename(path+".pending", path); e != nil {
		return e
	}
	dir, e := os.Open(filepath.Dir(path))
	if e != nil {
		return e
	}
	defer dir.Close()
	return dir.Sync()
}
func (c *client) deliver(t Task, r *Receipt, path string) error {
	q, e := c.call("Email/query", map[string]any{"filter": map[string]any{"header": []string{"Message-ID", r.MessageID}}, "limit": 2})
	if e != nil {
		return e
	}
	found := ids(q)
	if len(found) > 1 {
		return errors.New("ambiguous message identity")
	}
	if len(found) == 1 {
		r.EmailID = found[0]
	}
	if r.State == "submission-attempted" || r.SubmissionID != "" {
		return c.verify(r)
	}
	identity, e := c.call("Identity/get", map[string]any{})
	if e != nil {
		return e
	}
	identityID := ""
	for _, x := range list(identity) {
		if x["email"] == c.credential.Username {
			identityID, _ = x["id"].(string)
		}
	}
	if identityID == "" {
		return errors.New("mailbox sender identity unavailable")
	}
	if r.EmailID == "" {
		mb, e := c.call("Mailbox/query", map[string]any{"filter": map[string]any{"role": "drafts"}, "limit": 2})
		if e != nil {
			return e
		}
		drafts := ids(mb)
		if len(drafts) != 1 {
			return errors.New("draft mailbox unavailable")
		}
		to := []map[string]string{}
		for _, a := range t.To {
			to = append(to, map[string]string{"email": a})
		}
		d, e := c.call("Email/set", map[string]any{"create": map[string]any{"task": map[string]any{"mailboxIds": map[string]bool{drafts[0]: true}, "keywords": map[string]bool{"$draft": true}, "from": []map[string]string{{"email": c.credential.Username}}, "to": to, "subject": t.Subject, "messageId": []string{strings.Trim(r.MessageID, "<>")}, "textBody": []map[string]string{{"partId": "body", "type": "text/plain"}}, "bodyValues": map[string]any{"body": map[string]string{"value": t.Text}}}}})
		if e != nil {
			return e
		}
		r.EmailID, e = created(d, "task")
		if e != nil {
			return e
		}
		r.State = "draft-created"
		if e = save(path, *r); e != nil {
			return e
		}
	}
	r.State = "submission-attempted"
	if e = save(path, *r); e != nil {
		return e
	}
	to := []map[string]string{}
	for _, a := range t.To {
		to = append(to, map[string]string{"email": a})
	}
	d, e := c.call("EmailSubmission/set", map[string]any{"create": map[string]any{"task": map[string]any{"emailId": r.EmailID, "identityId": identityID, "envelope": map[string]any{"mailFrom": map[string]string{"email": c.credential.Username}, "rcptTo": to}}}})
	if e != nil {
		return e
	}
	r.SubmissionID, e = created(d, "task")
	if e != nil {
		return e
	}
	r.State = "submitted"
	if e = save(path, *r); e != nil {
		return e
	}
	return c.verify(r)
}
func (c *client) verify(r *Receipt) error {
	if r.SubmissionID == "" {
		q, e := c.call("EmailSubmission/query", map[string]any{"filter": map[string]any{"emailIds": []string{r.EmailID}}, "limit": 2})
		if e != nil {
			return e
		}
		a := ids(q)
		if len(a) != 1 {
			return errors.New("submission outcome unknown; no automatic resend")
		}
		r.SubmissionID = a[0]
	}
	d, e := c.call("EmailSubmission/get", map[string]any{"ids": []string{r.SubmissionID}})
	if e != nil {
		return e
	}
	a := list(d)
	if len(a) != 1 {
		return errors.New("submission receipt unavailable")
	}
	m, _ := a[0]["deliveryStatus"].(map[string]any)
	r.Delivered = 0
	for _, x := range m {
		v, _ := x.(map[string]any)
		if v["delivered"] == "yes" {
			r.Delivered++
		}
	}
	if r.Delivered == r.Recipients {
		r.State = "delivered"
	}
	return nil
}
func (c *client) receive(t Task) error {
	if !regexp.MustCompile(`^<town-[a-f0-9]{64}@re8ch\.com>$`).MatchString(t.ReceiveMessageID) || !peers[t.Sender] || t.Sender == t.Agent {
		return errors.New("peer receipt selector rejected")
	}
	d, e := c.call("Email/query", map[string]any{"filter": map[string]any{"header": []string{"Message-ID", t.ReceiveMessageID}}, "limit": 2})
	if e != nil {
		return e
	}
	a := ids(d)
	if len(a) != 1 {
		return errors.New("peer message not uniquely received")
	}
	d, e = c.call("Email/get", map[string]any{"ids": a, "properties": []string{"id", "from", "to", "messageId"}})
	if e != nil {
		return e
	}
	x := list(d)
	if len(x) != 1 {
		return errors.New("peer message receipt unavailable")
	}
	from, _ := x[0]["from"].([]any)
	to, _ := x[0]["to"].([]any)
	sender, recipient := false, false
	for _, value := range from {
		m, _ := value.(map[string]any)
		sender = sender || m["email"] == t.Sender+"@re8ch.com"
	}
	for _, value := range to {
		m, _ := value.(map[string]any)
		recipient = recipient || m["email"] == c.credential.Username
	}
	if !sender || !recipient {
		return errors.New("peer mailbox envelope mismatch")
	}
	return json.NewEncoder(os.Stdout).Encode(map[string]any{"agent": t.Agent, "messageId": t.ReceiveMessageID, "emailId": a[0], "state": "received", "sender": t.Sender})
}
func run() error {
	if len(os.Args) != 3 || (os.Args[1] != "send" && os.Args[1] != "check" && os.Args[1] != "receive") {
		return errors.New("usage: agent-mail-task check|send|receive task.json")
	}
	raw, e := os.ReadFile(os.Args[2])
	if e != nil || len(raw) > 40000 {
		return errors.New("task file rejected")
	}
	var t Task
	if json.Unmarshal(raw, &t) != nil {
		return errors.New("task JSON rejected")
	}
	if e = validTask(t); e != nil {
		return e
	}
	var credential Credential
	if e = privateJSON(base+"/jmap-credential.json", &credential); e != nil {
		return e
	}
	if credential.Origin != origin || credential.Username != t.Agent+"@re8ch.com" || !strings.HasPrefix(credential.Password, "app_") {
		return errors.New("mailbox credential owner rejected")
	}
	var endpoint Endpoint
	b, e := os.ReadFile(base + "/jmap-endpoint.json")
	if e != nil || json.Unmarshal(b, &endpoint) != nil {
		return errors.New("JMAP endpoint unavailable")
	}
	h, e := transport(endpoint, time.Now())
	if e != nil {
		return e
	}
	c := client{http: h, credential: credential}
	if e = c.connect(); e != nil {
		return e
	}
	if os.Args[1] == "receive" {
		return c.receive(t)
	}
	sum := sha256.Sum256(raw)
	digest := hex.EncodeToString(sum[:])
	r := Receipt{TaskRef: t.TaskRef, Agent: t.Agent, MessageID: "<town-" + digest + "@re8ch.com>", State: "planned", Recipients: len(t.To), ContentHash: digest}
	if os.Args[1] == "check" {
		return json.NewEncoder(os.Stdout).Encode(r)
	}
	dir := base + "/mail-tasks"
	if e = os.MkdirAll(dir, 0700); e != nil {
		return e
	}
	if s, e := os.Lstat(dir); e != nil || !s.IsDir() || s.Mode().Perm() != 0700 {
		return errors.New("private receipt directory rejected")
	}
	lock, e := os.OpenFile(filepath.Join(dir, digest+".lock"), os.O_CREATE|os.O_RDWR|syscall.O_NOFOLLOW, 0600)
	if e != nil {
		return e
	}
	defer lock.Close()
	if e = syscall.Flock(int(lock.Fd()), syscall.LOCK_EX|syscall.LOCK_NB); e != nil {
		return errors.New("task already running")
	}
	path := filepath.Join(dir, digest+".json")
	if b, e := os.ReadFile(path); e == nil {
		if json.Unmarshal(b, &r) != nil || r.ContentHash != digest {
			return errors.New("private receipt rejected")
		}
	}
	if e = c.deliver(t, &r, path); e != nil {
		return e
	}
	if e = save(path, r); e != nil {
		return e
	}
	return json.NewEncoder(os.Stdout).Encode(r)
}
func main() {
	if e := run(); e != nil {
		json.NewEncoder(os.Stdout).Encode(map[string]any{"ok": false, "error": e.Error()})
		os.Exit(1)
	}
}
