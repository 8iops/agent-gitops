package eighti

import (
	"bytes"
	"context"
	"encoding/base64"
	"encoding/json"
	"io"
	"net/http"
	"regexp"
	"time"
)

type deviceReview struct {
	Subject  string    `json:"subjectId"`
	Runtime  string    `json:"runtimeUID"`
	Key      string    `json:"keyId"`
	Public   string    `json:"publicKey"`
	Until    time.Time `json:"validUntil"`
	Deadline time.Time `json:"approveBefore"`
}

var deviceID = regexp.MustCompile("^[a-f0-9]{8}-[a-f0-9]{4}-[a-f0-9]{4}-[a-f0-9]{4}-[a-f0-9]{12}$")

func (d deviceReview) valid(now time.Time) bool {
	key, err := base64.RawURLEncoding.Strict().DecodeString(d.Public)
	return err == nil && len(key) == 32 && len(d.Public) == 43 && deviceID.MatchString(d.Subject) && deviceID.MatchString(d.Runtime) && deviceID.MatchString(d.Key) && d.Until.After(now) && !d.Until.After(now.Add(7*24*time.Hour)) && d.Deadline.After(now) && !d.Deadline.After(now.Add(15*time.Minute))
}

// Use the route recipient as the identity boundary. The browser can select
// only a stored request digest, never a subject, public key or lifetime.
func (r *Runtime) offerDevice(ctx context.Context, p Principal, route string, d deviceReview) (any, error) {
	if p.Organization != "re8ch" || p.Subject != d.Subject || !d.valid(time.Now()) {
		return nil, fail(403, "invalid_device_offer")
	}
	raw, _ := json.Marshal(d)
	res, err := r.s.db.ExecContext(ctx, `INSERT INTO eighti.hive_events(tenant,route_ref,event_key,occurred_at,entry)
 SELECT tenant,route_ref,encode(sha256(convert_to($4::text,'UTF8')),'hex'),now(),jsonb_build_object('kind','device_offer','data',$4::text::jsonb)
 FROM eighti.inbox_routes WHERE tenant=$1 AND route_ref=$2 AND recipient=$3 AND route_kind='agent' AND route_ref='direct:'||agent_ref AND agent_ref LIKE 'centurion-%' AND expires_at>now()
 ON CONFLICT DO NOTHING`, p.Organization, route, p.Subject, string(raw))
	if err != nil {
		return nil, err
	}
	n, _ := res.RowsAffected()
	return map[string]bool{"created": n == 1}, nil
}

type pendingDevice struct {
	Route  string       `json:"route"`
	Ref    string       `json:"ref"`
	Device deviceReview `json:"device"`
}

func (r *Runtime) reviewDevices(ctx context.Context, req *http.Request, p Principal) (any, error) {
	if p.Organization != "re8ch" || p.Role != "admin" || ctx.Value(pageKey{}) == nil {
		return nil, fail(403, "device_review_denied")
	}
	var selection struct {
		Ref string `json:"ref"`
	}
	if decode(req, &selection) != nil {
		return nil, fail(400, "invalid_selection")
	}
	rows, err := r.s.db.QueryContext(ctx, `SELECT DISTINCT ON(h.route_ref) h.route_ref,h.event_key,h.entry->'data'
 FROM eighti.hive_events h JOIN eighti.inbox_routes r USING(tenant,route_ref) JOIN eighti.inbox_grants g USING(tenant,route_ref)
 WHERE h.tenant=$1 AND g.sender=$2 AND r.recipient<>$2 AND r.recipient=h.entry->'data'->>'subjectId' AND least(r.expires_at,g.expires_at)>now()
 AND h.entry->>'kind'='device_offer' AND h.received_at>now()-interval '15 minutes'
 AND NOT EXISTS(SELECT FROM eighti.hive_events a WHERE a.tenant=h.tenant AND a.route_ref=h.route_ref AND a.event_key='approved-'||h.event_key)
 ORDER BY h.route_ref,h.received_at DESC`, p.Organization, p.Subject)
	if err != nil {
		return nil, err
	}
	defer rows.Close()
	list := []pendingDevice{}
	for rows.Next() {
		var item pendingDevice
		var raw []byte
		if err = rows.Scan(&item.Route, &item.Ref, &raw); err != nil {
			return nil, err
		}
		if json.Unmarshal(raw, &item.Device) == nil && item.Device.valid(time.Now()) {
			list = append(list, item)
		}
	}
	if err = rows.Err(); err != nil {
		return nil, err
	}
	if selection.Ref == "" {
		return list, nil
	}
	for _, item := range list {
		if item.Ref != selection.Ref {
			continue
		}
		if err = approveDevice(ctx, req.Header.Get("Authorization"), item.Device); err != nil {
			return nil, err
		}
		_, err = r.s.db.ExecContext(ctx, `INSERT INTO eighti.hive_events(tenant,route_ref,event_key,occurred_at,entry) VALUES($1,$2,$3,now(),'{"kind":"device_approved"}') ON CONFLICT DO NOTHING`, p.Organization, item.Route, "approved-"+item.Ref)
		if err != nil {
			return nil, err
		}
		return map[string]string{"approved": item.Ref}, nil
	}
	return nil, fail(409, "request_expired_or_changed")
}

// UserHub alone distinguishes an independent owner from a workspace admin.
func approveDevice(ctx context.Context, auth string, d deviceReview) error {
	raw, _ := json.Marshal(map[string]any{"p_action": "approve", "p_tenant": "re8ch", "p_key": d.Key, "p_subject": d.Subject, "p_runtime": d.Runtime, "p_public": d.Public, "p_until": d.Until})
	req, err := http.NewRequestWithContext(ctx, "POST", "https://db-rw.re8ch.com/identity/rest/v1/rpc/agent_key_enrollment", bytes.NewReader(raw))
	if err != nil {
		return err
	}
	req.Header.Set("Authorization", auth)
	req.Header.Set("Content-Type", "application/json")
	client := http.Client{Timeout: 10 * time.Second, CheckRedirect: func(*http.Request, []*http.Request) error { return http.ErrUseLastResponse }}
	res, err := client.Do(req)
	if err != nil {
		return fail(502, "owner_authority_unavailable")
	}
	defer res.Body.Close()
	if res.StatusCode == 403 || res.StatusCode == 401 {
		return fail(403, "owner_approval_denied")
	}
	var reply struct{ State, KeyID string }
	if res.StatusCode != 200 || json.NewDecoder(io.LimitReader(res.Body, 4096)).Decode(&reply) != nil || reply.State != "approved" || reply.KeyID != d.Key {
		return fail(502, "approval_unconfirmed")
	}
	return nil
}
