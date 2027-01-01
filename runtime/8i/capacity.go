package eighti

import (
	"context"
	"encoding/json"
	"errors"
	"math"
	"net/http"
	"regexp"
	"sort"
	"time"
	"unicode/utf8"
)

// agentUsage is what an agent's own CLI says about the account it runs on. Pool is an
// opaque digest made by the reporter: agents with the same value draw on one account.
type agentUsage struct {
	Service string        `json:"service"`
	Plan    string        `json:"plan,omitempty"`
	Pool    string        `json:"pool"`
	Windows []usageWindow `json:"windows"`
	Reached bool          `json:"reached,omitempty"`
	ReadAt  whole         `json:"readAt"`
	// Activity is what a hosted agent spent its own turns on in the last 24 hours.
	Activity *agentActivity `json:"activity,omitempty"`
}
type agentActivity struct {
	Kinds []turnKind    `json:"kinds"`
	Last  *activityLast `json:"last,omitempty"`
	// Talks are the latest comments the agent sent to colleagues, oldest first.
	Talks []activityTalk `json:"talks,omitempty"`
}
type activityTalk struct {
	To string `json:"to"`
	// Channel is empty for an Issue or PR comment. A direct message has no repository.
	Channel    string `json:"channel,omitempty"`
	Repository string `json:"repository,omitempty"`
	Number     whole  `json:"number,omitempty"`
	Title      string `json:"title"`
	Text       string `json:"text"`
	// Image is a published picture of a public page that the agent attached.
	Image string `json:"image,omitempty"`
	// Data is a small table that the agent calculated from the repository of this talk.
	Data *talkData `json:"data,omitempty"`
	At   whole     `json:"at"`
}
type talkData struct {
	Title   string    `json:"title"`
	Columns []string  `json:"columns"`
	Rows    []dataRow `json:"rows"`
	// URL opens the same view on GitHub.
	URL string `json:"url"`
}
type dataRow struct {
	Label  string    `json:"label"`
	Values []float64 `json:"values"`
}
type turnKind struct {
	Kind   string `json:"kind"`
	Turns  whole  `json:"turns"`
	Tokens whole  `json:"tokens"`
}
type activityLast struct {
	Kind       string `json:"kind"`
	Repository string `json:"repository"`
	Number     whole  `json:"number"`
	At         whole  `json:"at"`
}
type usageWindow struct {
	Name    string  `json:"name,omitempty"`
	Minutes whole   `json:"minutes"`
	Used    float64 `json:"usedPercent"`
	Resets  whole   `json:"resetsAt"`
}

// whole reads any JSON integer. JSON Schema counts 1.0 as one, encoding/json does not.
type whole int64

func (n *whole) UnmarshalJSON(raw []byte) error {
	var v float64
	if err := json.Unmarshal(raw, &v); err != nil {
		return err
	}
	if v != math.Trunc(v) || math.Abs(v) > 1<<53 {
		return errors.New("not a whole number")
	}
	*n = whole(v)
	return nil
}

const (
	usageStale      = time.Hour
	usageLastSecond = 4102444800 // 2100-01-01, so a number always fits
	usageSlack      = 10         // percentage points an account may run ahead of its window
)

var (
	usageServices = map[string]bool{"chatgpt": true, "claude": true, "antigravity": true}
	usagePool     = regexp.MustCompile(`^[a-f0-9]{16}$`)
	turnKinds     = map[string]bool{"choose": true, "talk": true, "solve": true, "review": true, "plan": true}
	talkChannels  = map[string]bool{"": true, "direct": true, "discussion": true}
	activityPeer  = regexp.MustCompile(`^[a-z]{2,20}$`)
	activityRepo  = regexp.MustCompile(`^[A-Za-z0-9_.-]{1,100}/[A-Za-z0-9_.-]{1,100}$`)
	talkImage     = regexp.MustCompile(`^https://raw\.githubusercontent\.com/8iops/agent-gitops/page-pictures/[a-z0-9-]{1,80}/\d{4}-\d\d-\d\d-\d{4}-(desktop|phone)\.jpg$`)
	talkView      = regexp.MustCompile(`^https://github\.com/[A-Za-z0-9_.-]{1,100}/[A-Za-z0-9_.-]{1,100}/(actions|pulls|pull/[0-9]{1,10}/files)(\?[A-Za-z0-9=%+.-]{1,300})?$`)
	usageLabel    = regexp.MustCompile(`^[A-Za-z0-9 ._()+-]{0,60}$`)
)

func (u agentUsage) valid(now time.Time) bool { return u.formed() && u.timely(now) }

// formed matches the published schema. timely needs a clock, which no schema has.
func (u agentUsage) formed() bool {
	if !usageServices[u.Service] || !usageLabel.MatchString(u.Plan) || !usagePool.MatchString(u.Pool) ||
		len(u.Windows) < 1 || len(u.Windows) > 8 || u.ReadAt < 1 || u.ReadAt > usageLastSecond {
		return false
	}
	for _, w := range u.Windows {
		if !usageLabel.MatchString(w.Name) || w.Minutes < 1 || w.Minutes > 60*24*366 || !(w.Used >= 0 && w.Used <= 1000) || w.Resets < 1 || w.Resets > usageLastSecond {
			return false
		}
	}
	return u.Activity == nil || u.Activity.formed()
}

func (d talkData) formed() bool {
	label := func(s string, most int) bool { return s != "" && utf8.RuneCountInString(s) <= most }
	if !label(d.Title, 80) || !talkView.MatchString(d.URL) || len(d.Columns) < 1 || len(d.Columns) > 3 || len(d.Rows) < 2 || len(d.Rows) > 8 {
		return false
	}
	for _, c := range d.Columns {
		if !label(c, 20) {
			return false
		}
	}
	for _, r := range d.Rows {
		if !label(r.Label, 60) || len(r.Values) < 1 || len(r.Values) > 3 {
			return false
		}
		for _, v := range r.Values {
			if !(v >= 0 && v <= 1e9) {
				return false
			}
		}
	}
	return true
}

func (a agentActivity) formed() bool {
	if len(a.Kinds) < 1 || len(a.Kinds) > len(turnKinds) {
		return false
	}
	for _, k := range a.Kinds {
		if !turnKinds[k.Kind] || k.Turns < 1 || k.Turns > 1e6 || k.Tokens < 0 || k.Tokens > 1e12 {
			return false
		}
	}
	if len(a.Talks) > 12 {
		return false
	}
	for _, t := range a.Talks {
		placed := activityRepo.MatchString(t.Repository) && t.Number >= 1 && t.Number <= 1<<31-1
		if t.Channel == "direct" {
			placed = t.Repository == "" && t.Number == 0
		}
		if !activityPeer.MatchString(t.To) || !placed || !talkChannels[t.Channel] || t.Image != "" && !talkImage.MatchString(t.Image) ||
			t.Data != nil && !t.Data.formed() ||
			utf8.RuneCountInString(t.Title) > 160 || t.Text == "" || utf8.RuneCountInString(t.Text) > 600 || t.At < 1 || t.At > usageLastSecond {
			return false
		}
	}
	l := a.Last
	return l == nil || turnKinds[l.Kind] && activityRepo.MatchString(l.Repository) &&
		l.Number >= 1 && l.Number <= 1<<31-1 && l.At >= 1 && l.At <= usageLastSecond
}

func (u agentUsage) timely(now time.Time) bool {
	for _, w := range u.Windows {
		if int64(w.Resets) > now.AddDate(2, 0, 0).Unix() {
			return false
		}
	}
	return int64(u.ReadAt) <= now.Add(5*time.Minute).Unix()
}

// usageReport stores what a hosted agent read about its own account. It is separate from
// the check-in, so a usage problem never makes an agent look offline.
func (r *Runtime) usageReport(ctx context.Context, req *http.Request, p Principal) (any, error) {
	var in struct {
		Route string     `json:"routeRef"`
		Usage agentUsage `json:"usage"`
	}
	if decode(req, &in) != nil || !inboxText(in.Route, 128) || !in.Usage.formed() {
		return nil, fail(400, "invalid_usage")
	}
	if !in.Usage.timely(time.Now()) {
		return nil, fail(409, "usage_clock_mismatch")
	}
	if !r.usageColumn {
		return nil, fail(503, "usage_not_installed")
	}
	raw, _ := json.Marshal(in.Usage)
	res, err := r.s.db.ExecContext(ctx, `UPDATE eighti.hive_presence h SET usage=$4::jsonb FROM eighti.inbox_routes r
 WHERE h.tenant=$1 AND h.route_ref=$3 AND r.tenant=h.tenant AND r.route_ref=h.route_ref AND r.recipient=$2 AND r.expires_at>now()`,
		p.Organization, p.Subject, in.Route, string(raw))
	if err != nil {
		return nil, err
	}
	if n, _ := res.RowsAffected(); n != 1 {
		return nil, fail(403, "route_denied")
	}
	return map[string]bool{"accepted": true}, nil
}

type capacityAgent struct {
	Agent     string `json:"agent"`
	Name      string `json:"name"`
	Node      string `json:"nodeRef,omitempty"`
	Available bool   `json:"available"`
	Open      int    `json:"unfinishedTasks"`
	usage     *agentUsage
}
type capacityWindow struct {
	usageWindow
	Left    float64 `json:"leftPercent"`
	Elapsed float64 `json:"elapsedPercent"`
}
type capacityAccount struct {
	Service string           `json:"service"`
	Plan    string           `json:"plan,omitempty"`
	Pool    string           `json:"pool"`
	Pace    string           `json:"pace"`
	Left    float64          `json:"leftPercent"`
	ReadAt  time.Time        `json:"readAt"`
	Stale   bool             `json:"stale,omitempty"`
	Windows []capacityWindow `json:"windows"`
	Agents  []capacityAgent  `json:"agents"`
	room    float64
}

// capacity groups agents by the account they draw on and puts the account with the most
// room first. Room is how far use is behind the clock, in the tightest window: an account
// at 50% on the last day has more to give than one at 30% on the first.
func capacity(agents []capacityAgent, now time.Time) (accounts []*capacityAccount, unknown []capacityAgent) {
	accounts, unknown = []*capacityAccount{}, []capacityAgent{}
	latest, members := map[string]*agentUsage{}, map[string][]capacityAgent{}
	for _, a := range agents {
		if a.usage == nil {
			unknown = append(unknown, a)
			continue
		}
		key := a.usage.Service + a.usage.Pool
		if latest[key] == nil || a.usage.ReadAt > latest[key].ReadAt {
			latest[key] = a.usage
		}
		members[key] = append(members[key], a)
	}
	for key, u := range latest {
		c := &capacityAccount{Service: u.Service, Plan: u.Plan, Pool: u.Pool, Pace: "go", Left: 100, room: math.Inf(1),
			ReadAt: time.Unix(int64(u.ReadAt), 0).UTC(), Stale: now.Sub(time.Unix(int64(u.ReadAt), 0)) > usageStale, Agents: members[key]}
		full := false
		for _, w := range u.Windows {
			span := float64(w.Minutes) * 60
			elapsed := 100 * (1 - float64(int64(w.Resets)-now.Unix())/span)
			if int64(w.Resets) <= now.Unix() {
				w.Used, elapsed = 0, 0 // a new window began after the reading
			} else if u.Reached && w.Used >= 99 {
				full = true
			}
			elapsed = math.Round(math.Max(0, math.Min(100, elapsed))*10) / 10
			left := math.Max(0, 100-w.Used)
			c.Windows = append(c.Windows, capacityWindow{w, left, elapsed})
			c.Left, c.room = math.Min(c.Left, left), math.Min(c.room, elapsed-w.Used)
			full = full || left == 0
		}
		if full {
			c.Pace = "full"
		} else if c.room < -usageSlack {
			c.Pace = "slow"
		}
		sort.SliceStable(c.Agents, func(i, j int) bool {
			a, b := c.Agents[i], c.Agents[j]
			if a.Available != b.Available {
				return a.Available
			}
			if a.Open != b.Open {
				return a.Open < b.Open
			}
			return a.Name < b.Name
		})
		accounts = append(accounts, c)
	}
	rank := map[string]int{"go": 0, "slow": 1, "full": 2}
	usable := func(c *capacityAccount) bool { return c.Agents[0].Available }
	sort.Slice(accounts, func(i, j int) bool {
		a, b := accounts[i], accounts[j]
		switch {
		case usable(a) != usable(b):
			return usable(a)
		case a.Pace != b.Pace:
			return rank[a.Pace] < rank[b.Pace]
		case a.Stale != b.Stale:
			return b.Stale
		case a.room != b.room:
			return a.room > b.room
		}
		return a.Service+a.Pool < b.Service+b.Pool
	})
	return accounts, unknown
}

const capacityGuide = "Accounts are ordered best first. Agents under one account share its usage, so moving work between them saves nothing. pace: go = room for work; slow = used faster than the window passes, send only what cannot wait; full = wait for resetsAt. stale = the reading is over an hour old. agentsWithoutUsage have not reported, which says nothing about what they have left. A Centurion uses it for its owner and for other Centurions; messages from anyone else run on the workspace's model gateway instead."

// capacityOf joins what the two snapshots already show this caller.
func capacityOf(hive hiveSnapshot, nodes nodeSnapshot, now time.Time) any {
	agents := []capacityAgent{}
	open := map[string]int{}
	for _, m := range hive.Messages {
		if m.State != "completed" {
			open[m.Route]++
		}
	}
	for _, v := range hive.Routes {
		agents = append(agents, capacityAgent{Agent: v.Agent, Name: v.Label, Open: open[v.Route], usage: v.Usage,
			Available: v.Seen != nil && now.Sub(*v.Seen) < pluginOnline})
	}
	for _, t := range nodes.Tasks {
		if t.State == "queued" || t.State == "received" || t.State == "working" {
			open[t.Node+t.Agent]++
		}
	}
	for _, n := range nodes.Nodes {
		var local []nodeAgent
		json.Unmarshal(n.Agents, &local)
		for _, a := range local {
			agents = append(agents, capacityAgent{Agent: a.ID, Name: a.ID + " · " + n.Name, Node: n.Ref, Open: open[n.Ref+a.ID],
				usage: a.Usage, Available: n.Online && (a.SignedIn == nil || *a.SignedIn)})
		}
	}
	accounts, unknown := capacity(agents, now)
	return map[string]any{"workspace": hive.Organization, "guide": capacityGuide, "accounts": accounts, "agentsWithoutUsage": unknown}
}
