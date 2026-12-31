package eighti

import (
	"context"
	"encoding/json"
	"errors"
	"net/http"
	"regexp"
	"strconv"
	"strings"
	"sync"
	"time"
)

// PublicDirectory is an explicit opt-in to publish Centurion availability
// without authentication. Without it the route does not exist.
type PublicDirectory struct {
	Organization string   `json:"organization"`
	Repositories []string `json:"repositories"`
}

type publicWork struct {
	Repository string    `json:"repository"`
	Number     int       `json:"number"`
	At         time.Time `json:"at"`
}

type publicAgent struct {
	AgentRef    string       `json:"agentRef"`
	DisplayName string       `json:"displayName"`
	Available   bool         `json:"available"`
	Work        []publicWork `json:"work"`
}

const (
	publicAgentTTL  = 30 * time.Second
	publicWorkLimit = 5
)

var (
	publicRepository = regexp.MustCompile(`^[A-Za-z0-9][A-Za-z0-9-]{0,38}/[A-Za-z0-9_.-]{1,100}$`)
	publicWorkRef    = regexp.MustCompile(`^github:pr:([^#]+)#([1-9][0-9]{0,8})$`)
)

func (r *Runtime) ConfigurePublicDirectory(v PublicDirectory) error {
	if !tenantName.MatchString(v.Organization) || len(v.Repositories) > 64 {
		return errors.New("invalid public directory")
	}
	for _, name := range v.Repositories {
		if !publicRepository.MatchString(name) {
			return errors.New("invalid public directory repository")
		}
	}
	r.public = &v
	return nil
}

// Anonymous callers share one cached snapshot, so they cannot drive database load.
func (r *Runtime) publicAgentRoutes(mux *http.ServeMux) {
	if r.public == nil {
		return
	}
	var mu sync.Mutex
	var body []byte
	var until time.Time
	mux.HandleFunc("GET /public/agents", func(w http.ResponseWriter, req *http.Request) {
		mu.Lock()
		defer mu.Unlock()
		if time.Now().After(until) {
			ctx, cancel := context.WithTimeout(context.WithoutCancel(req.Context()), 3*time.Second)
			defer cancel()
			body = nil
			if agents, err := r.publicAgents(ctx); err == nil {
				body, _ = json.Marshal(map[string]any{"agents": agents})
			}
			// Failures are cached too, for the same reason.
			until = time.Now().Add(publicAgentTTL)
		}
		w.Header().Set("Access-Control-Allow-Origin", "*")
		w.Header().Set("X-Content-Type-Options", "nosniff")
		if body == nil {
			w.Header().Set("Cache-Control", "no-store")
			http.Error(w, "unavailable", http.StatusServiceUnavailable)
			return
		}
		w.Header().Set("Content-Type", "application/json")
		w.Header().Set("Cache-Control", "public, max-age=30")
		w.Write(body)
	})
}

const centurionRoutes = ` FROM eighti.inbox_routes r LEFT JOIN eighti.hive_presence h USING(tenant,route_ref)
 WHERE r.tenant=$1 AND r.route_kind='agent' AND r.agent_ref LIKE 'centurion-%' AND r.route_ref='direct:'||r.agent_ref AND r.expires_at>now()
 ORDER BY r.agent_ref LIMIT 200`

// Only the fields of publicAgent leave this function. Senders, messages, exact
// check-in times and repositories outside the allowlist stay private.
func (r *Runtime) publicAgents(ctx context.Context) ([]publicAgent, error) {
	// An idle Centurion checks in about every 5 minutes; one turn may take 500 seconds.
	rows, err := r.s.db.QueryContext(ctx, `SELECT r.agent_ref,r.label,coalesce(h.seen_at>now()-interval '10 minutes',false)
`+centurionRoutes, r.public.Organization)
	if err != nil {
		return nil, err
	}
	defer rows.Close()
	agents, index := []publicAgent{}, map[string]int{}
	for rows.Next() {
		a := publicAgent{Work: []publicWork{}}
		if err = rows.Scan(&a.AgentRef, &a.DisplayName, &a.Available); err != nil {
			return nil, err
		}
		index[a.AgentRef] = len(agents)
		agents = append(agents, a)
	}
	if err = rows.Err(); err != nil || len(r.public.Repositories) == 0 {
		return agents, err
	}
	var ledger bool
	if err = r.s.db.QueryRowContext(ctx, `SELECT to_regclass('eighti.agent_activity_events') IS NOT NULL AND to_regclass('eighti.meta_objects') IS NOT NULL`).Scan(&ledger); err != nil || !ledger {
		return agents, err
	}
	work, err := r.s.db.QueryContext(ctx, `SELECT m.ref,a.work_ref,max(a.occurred_at) AS at
 FROM eighti.agent_activity_events a JOIN eighti.meta_objects m ON m.tenant=a.tenant AND m.subject=a.subject AND m.kind='agent' AND NOT m.revoked
 WHERE a.tenant=$1 AND a.occurred_at>now()-interval '30 days' AND a.occurred_at<=now()
 AND split_part(substr(a.work_ref,11),'#',1)=ANY(string_to_array($2,',')) AND a.work_ref LIKE 'github:pr:%'
 GROUP BY 1,2 ORDER BY at DESC,2 LIMIT 1000`, r.public.Organization, strings.Join(r.public.Repositories, ","))
	if err != nil {
		return nil, err
	}
	defer work.Close()
	for work.Next() {
		var ref, target string
		var at time.Time
		if err = work.Scan(&ref, &target, &at); err != nil {
			return nil, err
		}
		i, ok := index[ref]
		match := publicWorkRef.FindStringSubmatch(target)
		if !ok || match == nil || len(agents[i].Work) >= publicWorkLimit {
			continue
		}
		n, _ := strconv.Atoi(match[2])
		agents[i].Work = append(agents[i].Work, publicWork{match[1], n, at.UTC().Truncate(time.Hour)})
	}
	return agents, work.Err()
}
