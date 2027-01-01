package eighti

import (
	"testing"
	"time"
)

func TestCapacityPrefersExpiringRoom(t *testing.T) {
	now := time.Unix(1_800_000_000, 0)
	use := func(pool string, age time.Duration, windows ...usageWindow) *agentUsage {
		return &agentUsage{Service: "chatgpt", Pool: pool, Windows: windows, ReadAt: whole(now.Add(-age).Unix())}
	}
	week := func(used float64, left time.Duration) usageWindow {
		return usageWindow{Minutes: 7 * 24 * 60, Used: used, Resets: whole(now.Add(left).Unix())}
	}
	const a, b, c, d = "aaaaaaaaaaaaaaaa", "bbbbbbbbbbbbbbbb", "cccccccccccccccc", "dddddddddddddddd"
	accounts, unknown := capacity([]capacityAgent{
		{Name: "One", Available: true, Open: 2, usage: use(a, 50*time.Minute, week(1, 160*time.Hour))},
		{Name: "Two", Available: true, usage: use(a, time.Minute, week(3, 160*time.Hour))},
		{Name: "Away", usage: use(a, time.Hour, week(0, 160*time.Hour))},
		{Name: "Ending", Available: true, usage: use(b, time.Minute, week(64, 11*time.Hour))},
		{Name: "Hasty", Available: true, usage: use(c, time.Minute, week(50, 150*time.Hour))},
		{Name: "Full", Available: true, usage: use(d, time.Minute, week(100, time.Hour))},
		{Name: "Silent", Available: true},
	}, now)
	if len(accounts) != 4 || len(unknown) != 1 || unknown[0].Name != "Silent" {
		t.Fatal(accounts, unknown)
	}
	for i, want := range []struct{ pool, pace string }{{b, "go"}, {a, "go"}, {c, "slow"}, {d, "full"}} {
		if accounts[i].Pool != want.pool || accounts[i].Pace != want.pace {
			t.Fatal(i, *accounts[i])
		}
	}
	// One account, its newest reading, and the free agent first.
	if got := accounts[1]; len(got.Agents) != 3 || got.Left != 97 || got.Agents[0].Name != "Two" || got.Agents[2].Name != "Away" {
		t.Fatal(*got)
	}
	// A window that ended after the reading is empty again, and the reading is old.
	accounts, _ = capacity([]capacityAgent{{Name: "x", usage: use(a, 3*time.Hour, week(100, -time.Hour))}}, now)
	if got := accounts[0]; got.Pace != "go" || got.Left != 100 || !got.Stale {
		t.Fatal(*got)
	}
}

func TestUsageRefusesAnythingElse(t *testing.T) {
	now := time.Now()
	good := func() agentUsage {
		return agentUsage{Service: "claude", Plan: "Max", Pool: "0123456789abcdef", ReadAt: whole(now.Unix()),
			Windows: []usageWindow{{Minutes: 300, Used: 10, Resets: whole(now.Add(time.Hour).Unix())}}}
	}
	if !good().valid(now) {
		t.Fatal("refused a good reading")
	}
	worked := func(u *agentUsage, kind, repository string) {
		u.Activity = &agentActivity{Kinds: []turnKind{{Kind: kind, Turns: 3, Tokens: 93318}},
			Last: &activityLast{Kind: kind, Repository: repository, Number: 179, At: whole(now.Unix())},
			Talks: []activityTalk{{To: "aurora", Repository: "a/b", Number: 2, Title: "标题", Text: "你怎么看？", At: whole(now.Unix())},
				{To: "nebula", Channel: "direct", Text: "私下问一句。", At: whole(now.Unix())},
				{To: "nebula", Channel: "discussion", Repository: "a/b", Number: 3, Text: "开个话题。", Image: "https://raw.githubusercontent.com/8iops/agent-gitops/page-pictures/8i-fyi/2027-01-01-0541-phone.jpg", At: whole(now.Unix())},
				{To: "nebula", Repository: "a/b", Number: 4, Text: "看失败。", Data: &talkData{Title: "默认分支最近 9 次检查", Columns: []string{"中位分钟", "失败"}, Rows: []dataRow{{"ci", []float64{6.5, 2}}, {"release", []float64{3, 0}}}, URL: "https://github.com/a/b/actions?query=branch%3Amain"}, At: whole(now.Unix())}}}
	}
	if u := good(); func() bool { worked(&u, "solve", "8iops/agent-gitops"); return !u.valid(now) }() {
		t.Fatal("refused good activity")
	}
	for name, change := range map[string]func(*agentUsage){
		"activity kind": func(u *agentUsage) { worked(u, "other", "8iops/agent-gitops") },
		"activity link": func(u *agentUsage) { worked(u, "solve", "8iops/agent-gitops/../x") },
		"talk to an address": func(u *agentUsage) {
			worked(u, "talk", "8iops/agent-gitops")
			u.Activity.Talks = []activityTalk{{To: "neo@example.com", Repository: "a/b", Number: 1, Text: "x", At: 1}}
		},
		"comment without a place": func(u *agentUsage) {
			worked(u, "talk", "8iops/agent-gitops")
			u.Activity.Talks = []activityTalk{{To: "aurora", Text: "x", At: 1}}
		},
		"unknown channel": func(u *agentUsage) {
			worked(u, "talk", "8iops/agent-gitops")
			u.Activity.Talks = []activityTalk{{To: "aurora", Channel: "email", Repository: "a/b", Number: 1, Text: "x", At: 1}}
		},
		"picture from elsewhere": func(u *agentUsage) {
			worked(u, "talk", "8iops/agent-gitops")
			u.Activity.Talks = []activityTalk{{To: "aurora", Repository: "a/b", Number: 1, Text: "x", At: 1, Image: "https://example.com/8i-fyi/2027-01-01-0541-phone.jpg"}}
		},
		"view from elsewhere": func(u *agentUsage) {
			worked(u, "talk", "8iops/agent-gitops")
			u.Activity.Talks = []activityTalk{{To: "aurora", Repository: "a/b", Number: 1, Text: "x", At: 1, Data: &talkData{Title: "x", Columns: []string{"n"}, Rows: []dataRow{{"a", []float64{1}}, {"b", []float64{2}}}, URL: "https://example.com/a/b/pulls"}}}
		},
		"data without numbers": func(u *agentUsage) {
			worked(u, "talk", "8iops/agent-gitops")
			u.Activity.Talks = []activityTalk{{To: "aurora", Repository: "a/b", Number: 1, Text: "x", At: 1, Data: &talkData{Title: "x", Columns: []string{"n"}, Rows: []dataRow{{"a", nil}, {"b", nil}}, URL: "https://github.com/a/b/pulls"}}}
		},
		"empty activity":               func(u *agentUsage) { u.Activity = &agentActivity{} },
		"account in place of a digest": func(u *agentUsage) { u.Pool = "neo@example.com" },
		"service":                      func(u *agentUsage) { u.Service = "other" },
		"plan":                         func(u *agentUsage) { u.Plan = "<b>" },
		"no window":                    func(u *agentUsage) { u.Windows = nil },
		"negative use":                 func(u *agentUsage) { u.Windows[0].Used = -1 },
		"no length":                    func(u *agentUsage) { u.Windows[0].Minutes = 0 },
		"future":                       func(u *agentUsage) { u.ReadAt = whole(now.Add(time.Hour).Unix()) },
	} {
		if u := good(); func() bool { change(&u); return u.valid(now) }() {
			t.Fatal("accepted", name)
		}
	}
}
