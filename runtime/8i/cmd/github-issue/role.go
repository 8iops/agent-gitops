package main

import (
	"context"
	"crypto/sha256"
	"encoding/json"
	"fmt"
	"os"
	"path/filepath"
	"regexp"
	"strings"
	"time"

	eighti "github.com/8iops/agent-gitops/runtime/8i"
)

const assignment = "https://github.com/8iops/agent-gitops/issues/999#issuecomment-7775398842"

type handoff struct {
	agent string
	id    int64
	body  string
}

var handoffs = map[string]handoff{
	"courier-of-8i": {"town-test-courier", 6221064, "Courier verified the message and left it unread. @host-of-8i[bot] please confirm the handoff."},
	"host-of-8i":    {"town-test-host", 6221069, "Host verified the message and left it unread. @scout-of-8i[bot] please check the result."},
	"scout-of-8i":   {"town-test-scout", 6221075, "Scout verified the message and left it unread. @courier-of-8i[bot] please close the loop."},
}

type roleApproval struct {
	Policy                                                                    policy
	RuntimeUID, UserID, AuthorizationID, TaskRef, MailProof, CheckpointSHA256 string
	ExpiresAt                                                                 time.Time
}

type completion struct {
	Guest   string                                                              `json:"completed_guest"`
	Applied bool                                                                `json:"result_applied"`
	Event   string                                                              `json:"event_id"`
	Task    string                                                              `json:"task_ref"`
	Native  struct{ RuntimeUID, AuthorizationID, EventSHA, EnvelopeSHA string } `json:"native_proof"`
	Receipt struct {
		Thread        string `json:"thread_id"`
		Runtime       string `json:"official_runtime"`
		Turn          string `json:"turn_status"`
		BudgetStopped bool   `json:"provider_budget_stopped"`
		Boundary      string `json:"sandbox_boundary"`

		Status     string
		Event      string `json:"event_id"`
		Task       string `json:"task_ref"`
		Source     string `json:"source_url"`
		Repo       string `json:"source_repository"`
		Revision   string `json:"source_revision"`
		Result     string `json:"task_result"`
		Report     string `json:"report_sha256"`
		Acceptance string `json:"runtime_acceptance"`
	}
}

type nativeProbe struct {
	EventID, EventSHA, EnvelopeSHA, AuthorizationID, RuntimeUID, UserID, TaskRef, SourceRepository, SourceRevision, TestAgent string
	CapturedProbe                                                                                                             struct {
		AssignmentCommentID                       int64
		MailProof, SharedTools, ReadStatus        string
		OrganizationMatched, NegativeAuthRejected bool
	}
}

func digest(b []byte) string { return fmt.Sprintf("%x", sha256.Sum256(b)) }

func (a roleApproval) verify(checkpoint, probe []byte) (handoff, error) {
	p := a.Policy
	h, ok := handoffs[roleSlug(p.App)]
	if !ok || p.Tenant != "re8ch" || p.Owner != "8iops" || p.Repo != "agent-gitops" || p.Number != 999 || p.OrganizationID != 334604670 || p.RepositoryID != 1435935941 || p.IssueID != 7004863279 || !time.Now().Before(a.ExpiresAt) || p.CommentSHA256 != digest([]byte(h.body)) || a.CheckpointSHA256 != digest(checkpoint) {
		return handoff{}, denied
	}
	var c completion
	var t nativeProbe
	if json.Unmarshal(checkpoint, &c) != nil || json.Unmarshal(probe, &t) != nil {
		return handoff{}, denied
	}
	r, n, b := c.Receipt, c.Native, t.CapturedProbe
	if r.Thread == "" || r.Runtime == "" || r.Turn != "completed" || r.BudgetStopped || r.Boundary != "isolated-guest-loopback" {
		return handoff{}, denied
	}
	if !c.Applied || c.Guest != h.agent || t.TestAgent != h.agent || r.Status != "completed" || (r.Result != "READY" && r.Result != "NO_ACTION") ||
		r.Source != assignment || r.Repo != "8iops/agent-gitops" || t.SourceRepository != r.Repo || t.SourceRevision != r.Revision || !regexp.MustCompile("^[0-9a-f]{40}$").MatchString(r.Revision) ||
		a.TaskRef == "" || c.Task != a.TaskRef || t.TaskRef != c.Task || r.Task != c.Task || c.Event == "" || t.EventID != c.Event || r.Event != c.Event ||
		!guestID.MatchString(a.UserID) || a.UserID != t.UserID || !guestID.MatchString(a.RuntimeUID) || a.RuntimeUID != t.RuntimeUID || n.RuntimeUID != t.RuntimeUID ||
		!guestID.MatchString(a.AuthorizationID) || a.AuthorizationID != t.AuthorizationID || t.AuthorizationID != n.AuthorizationID ||
		n.EventSHA != digest([]byte(c.Event)) || n.EventSHA != t.EventSHA || n.EnvelopeSHA != t.EnvelopeSHA || r.Acceptance != "own-mcp-read:"+digest(probe) {
		return handoff{}, denied
	}
	hash := regexp.MustCompile("^[0-9a-f]{64}$")
	if !hash.MatchString(n.EnvelopeSHA) || !hash.MatchString(r.Report) || !hash.MatchString(a.MailProof) || b.MailProof != a.MailProof || b.AssignmentCommentID != 7775398842 || b.SharedTools != "mail_query+fetch_issue" || b.ReadStatus != "succeeded" || !b.OrganizationMatched || !b.NegativeAuthRejected {
		return handoff{}, denied
	}
	return h, nil
}

// Reserve before POST. A lost response must never allow an automatic retry.
func reserve(dir, agent string) error {
	d, err := os.Open(dir)
	if err != nil {
		return denied
	}
	defer d.Close()
	info, err := d.Stat()
	if err != nil || !info.IsDir() || info.Mode().Perm()&0077 != 0 {
		return denied
	}
	f, err := os.OpenFile(filepath.Join(dir, agent+".reserved"), os.O_WRONLY|os.O_CREATE|os.O_EXCL, 0600)
	if err != nil {
		return denied
	}
	if f.Close() != nil || d.Sync() != nil {
		return denied
	}
	return nil
}

func (g github) reply(ctx context.Context, auth eighti.Authenticator, bearer string, a roleApproval) error {
	checkpoint, err := boundedPrivateFile(os.Getenv("EIGHTI_PUMP_CHECKPOINT"), 512<<10)
	if err != nil {
		return denied
	}
	probe, err := boundedPrivateFile(os.Getenv("EIGHTI_TOOL_PROBE"), 64000)
	if err != nil {
		return denied
	}
	h, err := a.verify(checkpoint, probe)
	if err != nil {
		return denied
	}
	result, err := g.runActor(ctx, auth, bearer, a.Policy, h.body, func() (string, error) {
		key, err := privateFile(os.Getenv("EIGHTI_APP_SIGNING_FILE"))
		if err != nil {
			return "", denied
		}
		return signIssuer(key, time.Now(), h.id)
	}, func(issue) error {
		if !time.Now().Before(a.ExpiresAt) {
			return denied
		}
		return reserve("/var/lib/8i/issue-999/7775398842", h.agent)
	}, h.id, roleSlug(a.Policy.App)+"[bot]")
	if err != nil {
		return err
	}
	return json.NewEncoder(os.Stdout).Encode(result)
}

func roleSlug(app string) string {
	if strings.HasPrefix(app, "8i-") {
		return strings.TrimPrefix(app, "8i-") + "-of-8i"
	}
	return app
}
