package eighti

import (
	"bytes"
	"context"
	"crypto/sha256"
	"database/sql"
	"encoding/json"
	"errors"
	"io"
	"net/http"
	"net/url"
	"regexp"
	"sort"
	"strings"
	"sync"
	"time"
)

// A node is a personal computer that runs an agent CLI for its owner. Identity pairs it
// and issues its token. Only the owner can see it or dispatch to it, and the token opens
// the /v1/node routes and nothing else.
const nodeOnline = 60 * time.Second

var (
	nodeWait    = 20 * time.Second
	nodeAgents  = map[string]bool{"codex": true, "claude": true, "agy": true}
	nodeVersion = regexp.MustCompile(`^[A-Za-z0-9 ._()+-]{0,60}$`)
	nodeCode    = regexp.MustCompile(`^[BCDFGHJKLMNPQRST]{8}$`)
	nodeBearer  = regexp.MustCompile(`^Bearer 8in_[A-Za-z0-9_-]{43}$`)
	stepTypes   = map[string]bool{"CommandExecution": true, "McpToolCall": true, "FileChange": true, "WebSearch": true, "Plan": true, "Other": true}
)

// NodeAuthority locates the Identity service that owns node credentials.
type NodeAuthority struct {
	Endpoint string `json:"endpoint"` // verifies a node token
	RPC      string `json:"rpc"`      // approves or revokes a node with its owner's session
}

type nodeIdentity struct {
	Node     string    `json:"nodeId"`
	Owner    string    `json:"userId"`
	Tenant   string    `json:"organizationRef"`
	Name     string    `json:"name"`
	Platform string    `json:"platform"`
	Audience string    `json:"audience"`
	Scope    string    `json:"scope"`
	Expires  time.Time `json:"expiresAt"`
}

type nodeAccess struct {
	NodeAuthority
	client http.Client
	mu     sync.Mutex
	seen   map[[32]byte]verifiedNode
}
type verifiedNode struct {
	nodeIdentity
	until time.Time
}

// EnableNodes requires migration 010. Without it no node route exists.
func (r *Runtime) EnableNodes(a NodeAuthority) error {
	for _, raw := range []string{a.Endpoint, a.RPC} {
		u, err := url.Parse(raw)
		if err != nil || u.Host == "" || u.User != nil || u.RawQuery != "" || (u.Scheme != "https" && u.Hostname() != "127.0.0.1") {
			return errors.New("invalid node authority")
		}
	}
	r.nodes = &nodeAccess{NodeAuthority: a, seen: map[[32]byte]verifiedNode{}, client: http.Client{Timeout: 10 * time.Second,
		CheckRedirect: func(*http.Request, []*http.Request) error { return http.ErrUseLastResponse }}}
	return nil
}

// call returns the PostgreSQL error code for a refused RPC, or an error for an outage.
func (n *nodeAccess) call(ctx context.Context, target, auth string, in, out any) (int, string, error) {
	raw, _ := json.Marshal(in)
	req, err := http.NewRequestWithContext(ctx, "POST", target, bytes.NewReader(raw))
	if err != nil {
		return 0, "", err
	}
	req.Header.Set("Authorization", auth)
	req.Header.Set("Content-Type", "application/json")
	res, err := n.client.Do(req)
	if err != nil {
		return 0, "", fail(503, "identity_unavailable")
	}
	defer res.Body.Close()
	body, err := io.ReadAll(io.LimitReader(res.Body, 8192))
	if err != nil {
		return 0, "", fail(503, "identity_unavailable")
	}
	if res.StatusCode != 200 {
		var refused struct {
			Code string `json:"code"`
		}
		json.Unmarshal(body, &refused)
		return res.StatusCode, refused.Code, nil
	}
	if json.Unmarshal(body, out) != nil {
		return 0, "", fail(503, "identity_unavailable")
	}
	return 200, "", nil
}

// verify remembers a good answer for a minute, so a suspended member loses the node
// within that time. A refusal or an outage is never remembered.
func (n *nodeAccess) verify(ctx context.Context, bearer string) (nodeIdentity, error) {
	key, now := sha256.Sum256([]byte(bearer)), time.Now()
	n.mu.Lock()
	known, ok := n.seen[key]
	for k, v := range n.seen {
		if now.After(v.until) {
			delete(n.seen, k)
		}
	}
	n.mu.Unlock()
	if ok && now.Before(known.until) {
		return known.nodeIdentity, nil
	}
	var id nodeIdentity
	status, _, err := n.call(ctx, n.Endpoint+"/identity", bearer, struct{}{}, &id)
	if err != nil {
		return id, err
	}
	if status == 401 || status == 403 {
		return id, fail(401, "node_credential_required")
	}
	if status != 200 {
		return id, fail(503, "identity_unavailable")
	}
	if id.Audience != "8i-node" || id.Scope != "node:tasks" || !deviceID.MatchString(id.Node) || !deviceID.MatchString(id.Owner) || id.Tenant == "" || !id.Expires.After(now) {
		return id, fail(401, "node_credential_required")
	}
	until := now.Add(time.Minute)
	if id.Expires.Before(until) {
		until = id.Expires
	}
	n.mu.Lock()
	n.seen[key] = verifiedNode{id, until}
	n.mu.Unlock()
	return id, nil
}

func (r *Runtime) nodeRoutes(mux *http.ServeMux, auth Authenticator) {
	if r.nodes == nil {
		return
	}
	mux.HandleFunc("POST /v1/node/sync", nodeEndpoint(r.syncNode))
	mux.HandleFunc("POST /v1/node/report", nodeEndpoint(r.reportNode))
	mux.HandleFunc("POST /v1/node/hive", nodeEndpoint(r.nodeHive))
	mux.HandleFunc("POST /v1/node/leave", nodeEndpoint(r.leaveNode))
	for path, handler := range map[string]func(context.Context, *http.Request, Principal) (any, error){
		"POST /internal/hive/node-pair": r.pairNode, "POST /internal/hive/node-remove": r.removeNode,
	} {
		mux.Handle(path, r.endpoint(auth, nodeOwner(handler)))
	}
	for path, handler := range map[string]func(context.Context, *http.Request, Principal) (any, error){
		"GET /internal/hive/nodes": r.listNodes, "POST /internal/hive/node-send": r.sendNode, "POST /internal/hive/node-cancel": r.cancelNode,
	} {
		mux.Handle(path, r.endpoint(auth, nodeOwnerOrPlugin(handler)))
	}
}

// Dispatching runs commands on a personal computer. Accept it only from a signed-in
// Hive page, never from an API bearer that an agent or connector might hold.
func nodeOwner(next func(context.Context, *http.Request, Principal) (any, error)) func(context.Context, *http.Request, Principal) (any, error) {
	return func(ctx context.Context, req *http.Request, p Principal) (any, error) {
		if page, _ := ctx.Value(pageKey{}).(*pageScope); page == nil {
			return nil, fail(403, "hive_session_required")
		}
		return next(ctx, req, p)
	}
}

// The plugin endpoint may also list, dispatch and cancel. An AI client holds that bearer,
// so the owner approves each of its tasks on the computer, whatever the computer's setting.
func nodeOwnerOrPlugin(next func(context.Context, *http.Request, Principal) (any, error)) func(context.Context, *http.Request, Principal) (any, error) {
	page := nodeOwner(next)
	return func(ctx context.Context, req *http.Request, p Principal) (any, error) {
		if fromPlugin(ctx) {
			return next(ctx, req, p)
		}
		return page(ctx, req, p)
	}
}

// Only the in-process plugin endpoint can set this key. No request header can.
func fromPlugin(ctx context.Context) bool {
	scope, _ := ctx.Value(connectorKey{}).(*pageScope)
	return scope != nil
}

// pluginTaskKey marks a task that must be approved on the computer.
const pluginTaskKey = "plugin:"

// nodeConfirms is what a node program sends when it honors that mark. A program that
// does not send it never receives such a task, because it might run it unasked.
const nodeConfirms = "X-8i-Node-Confirm"

// Node calls repeat every few seconds, so they do not write operation records.
func nodeEndpoint(handler func(context.Context, *http.Request) (any, error)) http.HandlerFunc {
	return func(w http.ResponseWriter, req *http.Request) {
		req.Body = http.MaxBytesReader(w, req.Body, 1<<18)
		result, err := handler(req.Context(), req)
		status, out := 200, map[string]any{"result": result}
		if err != nil {
			var f failure
			if !errors.As(err, &f) {
				f = failure{503, "node_service_unavailable"}
			}
			status, out = f.status, map[string]any{"error": APIError{f.code, f.code}}
		}
		w.Header().Set("Content-Type", "application/json")
		w.Header().Set("Cache-Control", "no-store")
		w.WriteHeader(status)
		json.NewEncoder(w).Encode(out)
	}
}

// pairNode shows the owner which computer asks, then approves it. Identity decides
// both with the owner's own session.
func (r *Runtime) pairNode(ctx context.Context, req *http.Request, p Principal) (any, error) {
	var in struct {
		Code    string `json:"code"`
		Approve bool   `json:"approve"`
	}
	if decode(req, &in) != nil {
		return nil, fail(400, "invalid_code")
	}
	code := strings.ToUpper(strings.NewReplacer("-", "", " ", "").Replace(in.Code))
	if !nodeCode.MatchString(code) {
		return nil, fail(400, "invalid_code")
	}
	var node struct {
		ID       string `json:"nodeId"`
		Name     string `json:"name"`
		Platform string `json:"platform"`
		State    string `json:"state"`
	}
	status, refused, err := r.nodes.call(ctx, r.nodes.RPC+"/node_key_review", req.Header.Get("Authorization"),
		map[string]any{"p_tenant": p.Organization, "p_code": code, "p_approve": in.Approve}, &node)
	switch {
	case err != nil:
		return nil, err
	case refused == "P0002":
		return nil, fail(404, "pairing_unavailable")
	case refused == "54000":
		return nil, fail(409, "node_limit")
	case refused == "42501" || status == 401 || status == 403:
		return nil, fail(403, "pairing_denied")
	case status != 200 || !deviceID.MatchString(node.ID):
		return nil, fail(502, "pairing_unconfirmed")
	}
	out := map[string]any{"name": node.Name, "platform": node.Platform}
	if !in.Approve {
		return out, nil
	}
	if node.State != "approved" {
		return nil, fail(502, "pairing_unconfirmed")
	}
	out["nodeRef"] = node.ID
	return out, r.saveNode(ctx, nodeIdentity{Node: node.ID, Owner: p.Subject, Tenant: p.Organization, Name: node.Name, Platform: node.Platform})
}

func (r *Runtime) saveNode(ctx context.Context, id nodeIdentity) error {
	_, err := r.s.db.ExecContext(ctx, `INSERT INTO eighti.nodes(node_ref,tenant,owner,name,platform) VALUES($1,$2,$3,$4,$5) ON CONFLICT DO NOTHING`,
		id.Node, id.Tenant, id.Owner, id.Name, id.Platform)
	return err
}

func (r *Runtime) nodeRef(ctx context.Context, req *http.Request) (string, error) {
	id, err := r.nodeCaller(ctx, req)
	return id.Node, err
}

func (r *Runtime) nodeCaller(ctx context.Context, req *http.Request) (nodeIdentity, error) {
	bearer := req.Header.Get("Authorization")
	if !nodeBearer.MatchString(bearer) {
		return nodeIdentity{}, fail(401, "node_credential_required")
	}
	id, err := r.nodes.verify(ctx, bearer)
	if err != nil {
		return id, err
	}
	if err = r.saveNode(ctx, id); err != nil {
		return id, err
	}
	var live bool
	err = r.s.db.QueryRowContext(ctx, `SELECT revoked_at IS NULL FROM eighti.nodes WHERE node_ref=$1 AND tenant=$2 AND owner=$3`, id.Node, id.Tenant, id.Owner).Scan(&live)
	if err == sql.ErrNoRows || err == nil && !live {
		return id, fail(410, "node_removed")
	}
	return id, err
}

// nodeHive shows a computer what its owner sees around it in Hive: the hosted agents the
// owner may message and the owner's other computers. An agent CLI on that computer could
// read the node key, so this returns names, times and counts and never a message, a reply
// or anything to dispatch with.
func (r *Runtime) nodeHive(ctx context.Context, req *http.Request) (any, error) {
	id, err := r.nodeCaller(ctx, req)
	if err != nil {
		return nil, err
	}
	var raw []byte
	err = r.s.db.QueryRowContext(ctx, `WITH routes AS (
 SELECT r.route_ref,r.agent_ref,r.label,h.seen_at
 FROM eighti.inbox_routes r JOIN eighti.inbox_grants g USING(tenant,route_ref)
 LEFT JOIN eighti.hive_presence h USING(tenant,route_ref)
 WHERE r.tenant=$1 AND g.sender=$2 AND r.expires_at>now() AND g.expires_at>now() AND r.route_kind='agent' AND r.route_ref='direct:'||r.agent_ref
 ), work AS (
 SELECT m.route_ref,count(*) AS tasks,count(*) FILTER (WHERE coalesce(t.state,'')<>'completed') AS open,
 coalesce(bool_or(t.state='working'),false) AS working
 FROM routes JOIN eighti.inbox_messages m USING(route_ref) LEFT JOIN eighti.hive_turns t USING(message_ref)
 WHERE m.tenant=$1 AND m.sender=$2 GROUP BY m.route_ref)
 SELECT jsonb_build_object('organizationRef',$1::text,
 'agents',coalesce((SELECT jsonb_agg(jsonb_build_object('agentRef',agent_ref,'name',label,'seenAt',extract(epoch FROM seen_at)::bigint*1000,
  'tasks',coalesce(tasks,0),'open',coalesce(open,0),'working',coalesce(working,false)) ORDER BY agent_ref) FROM routes LEFT JOIN work USING(route_ref)),'[]'),
 'nodes',coalesce((SELECT jsonb_agg(jsonb_build_object('nodeRef',node_ref,'name',name,'agents',(SELECT coalesce(jsonb_agg(a->>'id'),'[]') FROM jsonb_array_elements(agents) a),
  'online',coalesce(seen_at>now()-make_interval(secs=>$4),false)) ORDER BY created_at,node_ref)
  FROM eighti.nodes WHERE tenant=$1 AND owner=$2 AND revoked_at IS NULL AND node_ref<>$3),'[]'))`,
		id.Tenant, id.Owner, id.Node, nodeOnline.Seconds()).Scan(&raw)
	return json.RawMessage(raw), err
}

type nodeAgent struct {
	ID       string      `json:"id"`
	Version  string      `json:"version"`
	SignedIn *bool       `json:"signedIn,omitempty"`
	Running  *bool       `json:"running,omitempty"`
	Usage    *agentUsage `json:"usage,omitempty"`
}
type nodeTask struct {
	Ref     string    `json:"taskRef"`
	Agent   string    `json:"agent"`
	Body    string    `json:"body"`
	State   string    `json:"state"`
	Confirm bool      `json:"confirm,omitempty"`
	Created time.Time `json:"createdAt"`
}

// syncNode is a heartbeat and a long poll in one outbound request. Any replica can
// answer it, because the wait only rereads PostgreSQL.
func (r *Runtime) syncNode(ctx context.Context, req *http.Request) (any, error) {
	ref, err := r.nodeRef(ctx, req)
	if err != nil {
		return nil, err
	}
	var in struct {
		Agents []nodeAgent `json:"agents"`
		Active []string    `json:"active"`
		Wait   bool        `json:"wait"`
	}
	if decode(req, &in) != nil || len(in.Agents) > len(nodeAgents) || len(in.Active) > 100 {
		return nil, fail(400, "invalid_sync")
	}
	seen := map[string]bool{}
	for i, a := range in.Agents {
		if !nodeAgents[a.ID] || seen[a.ID] || !nodeVersion.MatchString(a.Version) {
			return nil, fail(400, "invalid_agent")
		}
		// A bad reading, such as one from a wrong clock, must not take the computer offline.
		if a.Usage != nil && !a.Usage.valid(time.Now()) {
			in.Agents[i].Usage = nil
		}
		seen[a.ID] = true
	}
	for _, id := range in.Active {
		if !strings.HasPrefix(id, "task_") || len(id) > 64 || strings.Contains(id, ",") {
			return nil, fail(400, "invalid_task")
		}
	}
	if in.Agents == nil {
		in.Agents = []nodeAgent{}
	}
	agents, _ := json.Marshal(in.Agents)
	active := strings.Join(in.Active, ",")
	var reported []byte
	if err = r.s.db.QueryRowContext(ctx, `UPDATE eighti.nodes SET seen_at=now(),agents=$2::jsonb WHERE node_ref=$1 AND revoked_at IS NULL RETURNING agents`, ref, string(agents)).Scan(&reported); err != nil {
		return nil, err
	}
	// A task that waited a day for an offline computer should not start by surprise.
	if _, err = r.s.db.ExecContext(ctx, `UPDATE eighti.node_tasks SET state='expired',updated_at=now() WHERE node_ref=$1 AND state='queued' AND created_at<now()-interval '24 hours'`, ref); err != nil {
		return nil, err
	}
	deadline := time.Now().Add(nodeWait)
	for {
		tasks, cancel, err := r.nodeWork(ctx, ref, active, req.Header.Get(nodeConfirms) == "1")
		if err != nil {
			return nil, err
		}
		if len(tasks) > 0 || len(cancel) > 0 || !in.Wait || time.Now().After(deadline) {
			return map[string]any{"tasks": tasks, "cancel": cancel, "reportedAgents": json.RawMessage(reported), "acceptsUsage": true}, nil
		}
		select {
		case <-ctx.Done():
			return nil, ctx.Err()
		case <-time.After(time.Second):
		}
	}
}

// nodeWork returns open tasks that the computer does not hold, with the state they had.
// A computer that restarted gets a "working" task back only to report it interrupted.
func (r *Runtime) nodeWork(ctx context.Context, ref, active string, confirms bool) ([]nodeTask, []string, error) {
	var live bool
	cancel := []string{}
	var raw []byte
	err := r.s.db.QueryRowContext(ctx, `SELECT revoked_at IS NULL,
 (SELECT coalesce(jsonb_agg(id),'[]') FROM unnest(string_to_array(nullif($2,''),',')) id
  WHERE NOT EXISTS(SELECT FROM eighti.node_tasks t WHERE t.node_ref=$1 AND t.task_ref=id AND t.state IN ('received','working')))
 FROM eighti.nodes WHERE node_ref=$1`, ref, active).Scan(&live, &raw)
	if err != nil {
		return nil, nil, err
	}
	if !live {
		return nil, nil, fail(410, "node_removed")
	}
	if err = json.Unmarshal(raw, &cancel); err != nil {
		return nil, nil, err
	}
	rows, err := r.s.db.QueryContext(ctx, `UPDATE eighti.node_tasks SET state=CASE state WHEN 'queued' THEN 'received' ELSE state END,updated_at=now()
 WHERE task_ref IN (SELECT task_ref FROM eighti.node_tasks WHERE node_ref=$1 AND state IN ('queued','received','working')
 AND task_ref<>ALL(string_to_array($2,',')) AND ($3 OR state='working' OR NOT starts_with(request_key,$4)) ORDER BY created_at LIMIT 20)
 RETURNING task_ref,agent,body,state,starts_with(request_key,$4),created_at`, ref, active, confirms, pluginTaskKey)
	if err != nil {
		return nil, nil, err
	}
	defer rows.Close()
	tasks := []nodeTask{}
	for rows.Next() {
		var t nodeTask
		if err = rows.Scan(&t.Ref, &t.Agent, &t.Body, &t.State, &t.Confirm, &t.Created); err != nil {
			return nil, nil, err
		}
		tasks = append(tasks, t)
	}
	sort.Slice(tasks, func(i, j int) bool { return tasks[i].Created.Before(tasks[j].Created) })
	return tasks, cancel, rows.Err()
}

// Steps name what ran, never the command line, path or output from the computer.
type nodeStep struct {
	Type   string `json:"type"`
	Tool   string `json:"tool,omitempty"`
	Failed bool   `json:"failed,omitempty"`
	MS     int64  `json:"ms,omitempty"`
}

func (r *Runtime) reportNode(ctx context.Context, req *http.Request) (any, error) {
	ref, err := r.nodeRef(ctx, req)
	if err != nil {
		return nil, err
	}
	var in struct {
		Task  string     `json:"taskRef"`
		State string     `json:"state"`
		Reply string     `json:"reply"`
		Steps []nodeStep `json:"steps"`
	}
	if decode(req, &in) != nil || !inboxText(in.Task, 64) || len(in.Reply) > 32768 || strings.ContainsRune(in.Reply, 0) || len(in.Steps) > 200 {
		return nil, fail(400, "invalid_report")
	}
	switch in.State {
	case "working", "completed", "failed", "declined", "interrupted":
	default:
		return nil, fail(400, "invalid_state")
	}
	for _, s := range in.Steps {
		if !stepTypes[s.Type] || (s.Tool != "" && !hiveTool.MatchString(s.Tool)) || s.MS < 0 {
			return nil, fail(400, "invalid_step")
		}
	}
	if in.Steps == nil {
		in.Steps = []nodeStep{}
	}
	steps, _ := json.Marshal(in.Steps)
	// A finished task never changes. Repeating the same final report is accepted, so a
	// lost response is safe to retry.
	res, err := r.s.db.ExecContext(ctx, `UPDATE eighti.node_tasks SET state=$3,reply=$4,steps=$5::jsonb,updated_at=now()
 WHERE node_ref=$1 AND task_ref=$2 AND (state IN ('received','working') OR (state=$3 AND reply=$4))`, ref, in.Task, in.State, in.Reply, string(steps))
	if err != nil {
		return nil, err
	}
	if n, _ := res.RowsAffected(); n != 1 {
		return nil, fail(409, "task_closed")
	}
	return map[string]bool{"accepted": true}, nil
}

func (r *Runtime) leaveNode(ctx context.Context, req *http.Request) (any, error) {
	ref, err := r.nodeRef(ctx, req)
	if err != nil {
		return nil, err
	}
	return r.endNode(ctx, ref)
}

func (r *Runtime) endNode(ctx context.Context, ref string) (any, error) {
	_, err := r.s.db.ExecContext(ctx, `WITH gone AS (UPDATE eighti.nodes SET revoked_at=now() WHERE node_ref=$1 AND revoked_at IS NULL RETURNING node_ref)
 UPDATE eighti.node_tasks SET state='cancelled',updated_at=now() WHERE node_ref IN (SELECT node_ref FROM gone) AND state IN ('queued','received','working')`, ref)
	return map[string]bool{"removed": err == nil}, err
}

func (r *Runtime) listNodes(ctx context.Context, _ *http.Request, p Principal) (any, error) {
	var raw []byte
	err := r.s.db.QueryRowContext(ctx, `WITH mine AS (SELECT * FROM eighti.nodes WHERE tenant=$1 AND owner=$2 AND revoked_at IS NULL),
 recent AS (SELECT t.* FROM mine JOIN eighti.node_tasks t USING(node_ref) ORDER BY t.created_at DESC,t.task_ref LIMIT 100)
 SELECT jsonb_build_object('organizationRef',$1::text,
 'nodes',coalesce((SELECT jsonb_agg(jsonb_build_object('nodeRef',node_ref,'name',name,'platform',platform,'agents',agents,'seenAt',seen_at,
  'online',coalesce(seen_at>now()-make_interval(secs=>$3),false)) ORDER BY created_at,node_ref) FROM mine),'[]'),
 'tasks',coalesce((SELECT jsonb_agg(jsonb_build_object('nodeRef',node_ref,'taskRef',task_ref,'agent',agent,'body',body,'state',state,
  'reply',reply,'steps',steps,'createdAt',created_at,'updatedAt',updated_at,'protocol',coalesce(to_jsonb(recent)->>'hive_protocol',$4::jsonb->task_ref->>0)) ORDER BY created_at,task_ref) FROM recent),'[]'))`,
		p.Organization, p.Subject, nodeOnline.Seconds(), r.live.snapshot(p, r.nodeOrigin)).Scan(&raw)
	return json.RawMessage(raw), err
}

func (r *Runtime) sendNode(ctx context.Context, req *http.Request, p Principal) (any, error) {
	var in struct {
		Node  string `json:"nodeRef"`
		Agent string `json:"agent"`
		Key   string `json:"requestKey"`
		Body  string `json:"body"`
	}
	if decode(req, &in) != nil || !inboxText(in.Node, 64) || !nodeAgents[in.Agent] || !inboxText(in.Key, 128) || !inboxText(in.Body, 8192) {
		return nil, fail(400, "invalid_task")
	}
	if fromPlugin(ctx) {
		in.Key = pluginTaskKey + in.Key
	}
	var known bool
	err := r.s.db.QueryRowContext(ctx, `SELECT EXISTS (SELECT FROM jsonb_array_elements(agents) a WHERE a->>'id'=$4 AND a->>'signedIn' IS DISTINCT FROM 'false') FROM eighti.nodes
 WHERE node_ref=$1 AND tenant=$2 AND owner=$3 AND revoked_at IS NULL`, in.Node, p.Organization, p.Subject, in.Agent).Scan(&known)
	if err == sql.ErrNoRows {
		return nil, fail(403, "node_denied")
	}
	if err != nil {
		return nil, err
	}
	if !known {
		return nil, fail(409, "agent_unavailable")
	}
	insert := `INSERT INTO eighti.node_tasks(task_ref,node_ref,request_key,agent,body) VALUES($1,$2,$3,$4,$5)`
	if r.nodeOrigin && fromPlugin(ctx) {
		insert = `INSERT INTO eighti.node_tasks(task_ref,node_ref,request_key,agent,body,hive_protocol) VALUES($1,$2,$3,$4,$5,'Plugin')`
	}
	taskID := randomID("task_")
	if _, err = r.s.db.ExecContext(ctx, insert+` ON CONFLICT(node_ref,request_key) DO NOTHING`,
		taskID, in.Node, in.Key, in.Agent, in.Body); err != nil {
		return nil, err
	}
	var ref string
	err = r.s.db.QueryRowContext(ctx, `SELECT task_ref FROM eighti.node_tasks WHERE node_ref=$1 AND request_key=$2 AND agent=$3 AND body=$4`, in.Node, in.Key, in.Agent, in.Body).Scan(&ref)
	if err == sql.ErrNoRows {
		return nil, fail(409, "request_key_reused")
	}
	if err == nil && ref == taskID && !r.nodeOrigin && fromPlugin(ctx) {
		r.live.record(p, ref, "Plugin", "")
	}
	return map[string]string{"taskRef": ref}, err
}

func (r *Runtime) cancelNode(ctx context.Context, req *http.Request, p Principal) (any, error) {
	var in struct {
		Task string `json:"taskRef"`
	}
	if decode(req, &in) != nil || !inboxText(in.Task, 64) {
		return nil, fail(400, "invalid_task")
	}
	res, err := r.s.db.ExecContext(ctx, `UPDATE eighti.node_tasks t SET state='cancelled',updated_at=now() FROM eighti.nodes n
 WHERE t.task_ref=$1 AND n.node_ref=t.node_ref AND n.tenant=$2 AND n.owner=$3 AND t.state IN ('queued','received','working')`, in.Task, p.Organization, p.Subject)
	if err != nil {
		return nil, err
	}
	if n, _ := res.RowsAffected(); n != 1 {
		return nil, fail(409, "task_closed")
	}
	return map[string]bool{"cancelled": true}, nil
}

func (r *Runtime) removeNode(ctx context.Context, req *http.Request, p Principal) (any, error) {
	var in struct {
		Node string `json:"nodeRef"`
	}
	if decode(req, &in) != nil || !inboxText(in.Node, 64) {
		return nil, fail(400, "invalid_node")
	}
	var ref string
	err := r.s.db.QueryRowContext(ctx, `SELECT node_ref FROM eighti.nodes WHERE node_ref=$1 AND tenant=$2 AND owner=$3 AND revoked_at IS NULL`, in.Node, p.Organization, p.Subject).Scan(&ref)
	if err == sql.ErrNoRows {
		return nil, fail(404, "node_unavailable")
	}
	if err != nil {
		return nil, err
	}
	// End access here first. If Identity does not answer, the computer drops its own
	// enrolment when it next connects and reads node_removed.
	if _, err = r.endNode(ctx, ref); err != nil {
		return nil, err
	}
	var done struct{ State string }
	status, _, err := r.nodes.call(ctx, r.nodes.RPC+"/node_key_revoke", req.Header.Get("Authorization"), map[string]string{"p_node": ref}, &done)
	return map[string]bool{"removed": true, "identityConfirmed": err == nil && status == 200 && done.State == "revoked"}, nil
}
