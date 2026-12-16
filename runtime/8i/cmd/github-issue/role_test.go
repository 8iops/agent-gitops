package main

import (
	"encoding/json"
	"os"
	"strings"
	"testing"
	"time"
)

func TestRoleApproval(t *testing.T) {
	for app, h := range handoffs {
		if id, _ := actor(app); id != 0 {
			t.Fatal("role reachable from generic writer")
		}
		a := roleApproval{Policy: policy{App: app, Tenant: "re8ch", Owner: "8iops", Repo: "agent-gitops", Number: 999, OrganizationID: 334604670, RepositoryID: 1435935941, IssueID: 7004863279, CommentSHA256: digest([]byte(h.body))}, TaskRef: "unit-task", UserID: "11111111-1111-1111-1111-111111111111", RuntimeUID: "22222222-2222-2222-2222-222222222222", AuthorizationID: "33333333-3333-3333-3333-333333333333", MailProof: digest([]byte("unit")), ExpiresAt: time.Now().Add(time.Hour)}
		p := nativeProbe{EventID: "unit-event", EventSHA: digest([]byte("unit-event")), EnvelopeSHA: digest([]byte("envelope")), TestAgent: h.agent, UserID: a.UserID, RuntimeUID: a.RuntimeUID, AuthorizationID: a.AuthorizationID, TaskRef: a.TaskRef, SourceRepository: "8iops/agent-gitops", SourceRevision: strings.Repeat("a", 40)}
		b := &p.CapturedProbe
		b.AssignmentCommentID, b.MailProof, b.SharedTools, b.ReadStatus, b.OrganizationMatched, b.NegativeAuthRejected = 7775398842, a.MailProof, "mail_query+fetch_issue", "succeeded", true, true
		c := completion{Applied: true, Guest: h.agent, Task: a.TaskRef, Event: p.EventID}
		c.Native.RuntimeUID, c.Native.AuthorizationID, c.Native.EventSHA, c.Native.EnvelopeSHA = a.RuntimeUID, a.AuthorizationID, p.EventSHA, p.EnvelopeSHA
		r := &c.Receipt
		r.Thread, r.Runtime, r.Turn, r.Boundary = "test", "unit", "completed", "isolated-guest-loopback"
		r.Event, r.Task, r.Source, r.Repo, r.Revision, r.Result, r.Status, r.Report = p.EventID, a.TaskRef, assignment, p.SourceRepository, p.SourceRevision, "READY", "completed", digest(nil)
		cases := map[string]func(*roleApproval, *nativeProbe, *completion){
			"ok":             func(*roleApproval, *nativeProbe, *completion) {},
			"other-guest":    func(_ *roleApproval, p *nativeProbe, _ *completion) { p.TestAgent = "other" },
			"old":            func(_ *roleApproval, p *nativeProbe, _ *completion) { p.CapturedProbe.AssignmentCommentID = 7764686960 },
			"blocked":        func(_ *roleApproval, _ *nativeProbe, c *completion) { c.Receipt.Result = "BLOCKED" },
			"model-only":     func(_ *roleApproval, p *nativeProbe, _ *completion) { p.CapturedProbe.MailProof = "" },
			"missing-thread": func(_ *roleApproval, _ *nativeProbe, c *completion) { c.Receipt.Thread = "" },
			"wrong-task":     func(a *roleApproval, _ *nativeProbe, _ *completion) { a.TaskRef = "other" },
			"expired":        func(a *roleApproval, _ *nativeProbe, _ *completion) { a.ExpiresAt = time.Time{} },
			"changed":        func(a *roleApproval, _ *nativeProbe, _ *completion) { a.Policy.CommentSHA256 = digest(nil) },
		}
		for name, edit := range cases {
			x, y, z := a, p, c
			edit(&x, &y, &z)
			probe, _ := json.Marshal(y)
			z.Receipt.Acceptance = "own-mcp-read:" + digest(probe)
			checkpoint, _ := json.Marshal(z)
			x.CheckpointSHA256 = digest(checkpoint)
			got, err := x.verify(checkpoint, probe)
			if (err == nil) != (name == "ok") || err == nil && got != h {
				t.Fatalf("%s/%s", app, name)
			}
			if _, err = x.verify(checkpoint, append(probe, ' ')); err == nil {
				t.Fatal("probe replaced")
			}
		}
	}
}

func TestReserveOnce(t *testing.T) {
	d := t.TempDir()
	if os.Chmod(d, 0700) != nil || reserve(d, "a") != nil || reserve(d, "a") == nil || reserve(d, "b") != nil {
		t.Fatal("unexpected reservation")
	}
}
