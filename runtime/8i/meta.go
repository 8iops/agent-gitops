package eighti

import (
	"context"
	"crypto/sha256"
	"database/sql"
	"encoding/hex"
	"encoding/json"
	"errors"
	"net/http"
	"strconv"
	"strings"
	"time"
)

type metaRef struct {
	Kind string `json:"kind"`
	Ref  string `json:"ref"`
}
type metaTool struct {
	Server   string `json:"serverRef"`
	Revision string `json:"revisionRef"`
	Name     string `json:"toolName"`
}
type metaRequest struct {
	Phase     string          `json:"phase"`
	Target    json.RawMessage `json:"target"`
	Expected  string          `json:"expectedRevision"`
	Operation metaTool        `json:"operation"`
	Args      map[string]any  `json:"arguments"`
	Hash      string          `json:"planHash"`
	Key       string          `json:"idempotencyKey"`
	Approval  string          `json:"approvalRef"`
}
type metaPlan struct {
	Request                      metaRequest
	Target, Effect               metaRef
	Instance, Owner, Role, Grant string
	Sequence                     int64
}
type metaScope struct {
	Principal
	tx                                                *sql.Tx
	instance, owner, service, server, revision, grant string
	sequence                                          int64
	target                                            metaRef
	version                                           string
	definition                                        map[string]any
	tools                                             []CatalogTool
}

func (r *Runtime) metaOperation(ctx context.Context, req *http.Request, p Principal) (any, error) {
	var in metaRequest
	if err := decodeCatalog(req, &in); err != nil {
		return nil, err
	}
	if in.Approval != "" {
		return nil, fail(403, "independent_approval_not_supported")
	}
	tx, e := r.s.db.BeginTx(ctx, nil)
	if e != nil {
		return nil, e
	}
	defer tx.Rollback()
	s := metaScope{Principal: p, tx: tx}
	out, e := s.run(ctx, in)
	if e != nil {
		return nil, e
	}
	if e = tx.Commit(); e != nil {
		return nil, fail(503, "meta_commit_unknown")
	}
	return out, nil
}

func (s *metaScope) run(ctx context.Context, in metaRequest) (any, error) {
	var tools []byte
	// Lock the active publication until the mutation commits. No cached grants.
	e := s.tx.QueryRowContext(ctx, `SELECT i.instance_ref,i.service_subject,i.owner_org,i.server_ref,h.revision_ref,h.sequence,v.tools
 FROM eighti.meta_instances i JOIN eighti.catalog_heads h USING(owner_org,server_ref)
 JOIN eighti.catalog_revisions v USING(owner_org,server_ref,revision_ref)
 JOIN eighti.catalog_audiences a USING(owner_org,server_ref,revision_ref)
 WHERE i.tenant=$1 AND a.audience_org=i.tenant AND h.active AND NOT v.revoked
 AND v.definition->>'class'='integration.mcp.meta' AND v.definition->>'bindingRef'=i.instance_ref
 AND v.definition->>'endpoint'='/v1/meta/operations' AND v.definition->>'protocol'='local-openapi'
 AND v.definition->>'authMode'='caller'
 FOR SHARE OF h,v,a`, s.Organization).Scan(&s.instance, &s.service, &s.owner, &s.server, &s.revision, &s.sequence, &tools)
	if errors.Is(e, sql.ErrNoRows) {
		return nil, fail(404, "meta_instance_not_found")
	}
	if e != nil || json.Unmarshal(tools, &s.tools) != nil {
		return nil, fail(503, "meta_instance_unavailable")
	}
	if strings.HasPrefix(s.Subject, "svc:") && s.Subject != s.service {
		return nil, fail(403, "installation_subject_mismatch")
	}
	var prior metaPlan
	var result []byte
	var key sql.NullString
	var fresh bool
	apply := in.Phase == "apply"
	hash, idem := in.Hash, in.Key
	if apply {
		var raw []byte
		e = s.tx.QueryRowContext(ctx, `SELECT plan,result,idempotency_key,expires_at>clock_timestamp() FROM eighti.mutation_plans
   WHERE tenant=$1 AND subject=$2 AND hash=$3 AND plan->>'Instance'=$4 FOR UPDATE`, s.Organization, s.Subject, hash, s.instance).Scan(&raw, &result, &key, &fresh)
		if e != nil || json.Unmarshal(raw, &prior) != nil {
			return nil, fail(409, "meta_plan_unavailable")
		}
		in = prior.Request
	}
	if e = s.resolve(ctx, in.Target, apply && key.Valid && in.Operation.Name == "access.revoke"); e != nil {
		return nil, e
	}
	if in.Phase == "describe" {
		available := []any{}
		for _, tool := range s.tools {
			if s.allowed(tool.Name) && tool.UpstreamName == tool.Name {
				available = append(available, map[string]any{"operation": metaTool{s.server, s.revision, tool.Name}, "approval": "policy", "inputSchema": tool.InputSchema})
			}
		}
		return map[string]any{"phase": "describe", "target": s.target, "revision": s.version, "definition": s.definition, "operations": available}, nil
	}
	if !s.allowed(in.Operation.Name) {
		return nil, fail(403, "meta_operation_denied")
	}
	if in.Operation.Server != s.server || in.Operation.Revision != s.revision {
		return nil, fail(409, "meta_publication_changed")
	}
	if e = s.validate(in); e != nil {
		return nil, e
	}
	if apply {
		if prior.Role != s.Role || prior.Owner != s.owner || prior.Target != s.target || prior.Sequence != s.sequence || prior.Grant != s.grant {
			return nil, fail(409, "meta_authority_changed")
		}
		if key.Valid {
			if key.String != "meta:"+idem {
				return nil, fail(409, "already_consumed")
			}
			return json.RawMessage(result), nil
		}
		if !fresh {
			return nil, fail(409, "expired_plan")
		}
	}
	if s.version != in.Expected {
		return nil, fail(409, "revision_conflict")
	}
	effect, verb, e := s.effect(ctx, in)
	if e != nil {
		return nil, e
	}
	if !apply {
		plan := metaPlan{in, s.target, effect, s.instance, s.owner, s.Role, s.grant, s.sequence}
		raw, _ := json.Marshal(plan)
		expiry := time.Now().UTC().Add(5 * time.Minute)
		bound, _ := json.Marshal([]any{s.Organization, s.Subject, plan, expiry, randomID("nonce_")})
		sum := sha256.Sum256(bound)
		hash = hex.EncodeToString(sum[:])
		_, e = s.tx.ExecContext(ctx, `INSERT INTO eighti.mutation_plans(hash,tenant,subject,expires_at,plan,state) VALUES($1,$2,$3,$4,$5,'Planned')`, hash, s.Organization, s.Subject, expiry, raw)
		if e != nil {
			return nil, e
		}
		return map[string]any{"phase": "plan", "target": s.target, "expectedRevision": s.version, "operation": in.Operation, "planHash": hash, "expiresAt": expiry, "approval": "policy", "changes": []any{map[string]any{"resource": effect, "effect": verb, "summary": in.Operation.Name}}}, nil
	}
	if effect != prior.Effect {
		return nil, fail(409, "meta_effect_changed")
	}
	var revision int64
	e = s.tx.QueryRowContext(ctx, `UPDATE eighti.meta_objects SET revision=revision+1 WHERE tenant=$1 AND instance_ref=$2 AND kind=$3 AND ref=$4 AND revision::text=$5 RETURNING revision`, s.Organization, s.instance, s.target.Kind, s.target.Ref, s.version).Scan(&revision)
	if e != nil {
		return nil, fail(409, "revision_conflict")
	}
	if e = s.execute(ctx, in, effect); e != nil {
		return nil, e
	}
	receipt := map[string]any{"phase": "apply", "target": s.target, "planHash": hash, "revision": strconv.FormatInt(revision, 10), "state": "Completed"}
	raw, _ := json.Marshal(receipt)
	res, e := s.tx.ExecContext(ctx, `UPDATE eighti.mutation_plans SET result=$1,state='verified',idempotency_key=$2,updated_at=now() WHERE hash=$3 AND state='Planned' AND expires_at>clock_timestamp()`, raw, "meta:"+idem, hash)
	if e != nil {
		return nil, fail(409, "idempotency_conflict")
	}
	if n, _ := res.RowsAffected(); n != 1 {
		return nil, fail(409, "expired_plan")
	}
	return receipt, nil
}

func (s *metaScope) resolve(ctx context.Context, raw json.RawMessage, replayRevocation bool) error {
	self := metaRef{"instance", s.instance}
	if s.Subject != s.service {
		self.Kind = "agent"
		e := s.tx.QueryRowContext(ctx, `SELECT ref FROM eighti.meta_objects WHERE tenant=$1 AND instance_ref=$2 AND kind='agent' AND subject=$3 AND NOT revoked`, s.Organization, s.instance, s.Subject).Scan(&self.Ref)
		if errors.Is(e, sql.ErrNoRows) {
			self = metaRef{}
		} else if e != nil {
			return e
		}
	}
	if self.Kind == "agent" && s.Role == "admin" {
		s.Role = "operator"
	}
	if string(raw) == `"self"` {
		s.target = self
	} else if json.Unmarshal(raw, &s.target) != nil {
		return fail(400, "invalid_target")
	}
	if s.target.Ref == "" || s.target != self && s.Role != "admin" {
		return fail(403, "meta_target_denied")
	}
	var b []byte
	e := s.tx.QueryRowContext(ctx, `SELECT revision::text,definition FROM eighti.meta_objects WHERE tenant=$1 AND instance_ref=$2 AND kind=$3 AND ref=$4 AND (NOT revoked OR $5) FOR UPDATE`, s.Organization, s.instance, s.target.Kind, s.target.Ref, replayRevocation).Scan(&s.version, &b)
	if errors.Is(e, sql.ErrNoRows) {
		return fail(404, "meta_target_missing")
	}
	if e != nil || json.Unmarshal(b, &s.definition) != nil {
		return fail(503, "meta_store_unavailable")
	}
	if self == s.target && s.Role != "admin" {
		e = s.tx.QueryRowContext(ctx, `SELECT ref FROM eighti.meta_objects WHERE tenant=$1 AND instance_ref=$2 AND kind='grant' AND NOT revoked
   AND (expires_at>clock_timestamp() OR (expires_at IS NULL AND definition->>'lifetime'='untilRevoked' AND NOT (definition ? 'expiresAt')))
   AND definition->'grantee'=definition->'resource' AND definition->'operation'->>'toolName'='definition.update'
   AND definition->'operation'->>'serverRef'=$6 AND definition->'resource'->>'ref'=$3 AND definition->'resource'->>'kind'=$4 AND definition->'operation'->>'revisionRef'=$5
   ORDER BY ref LIMIT 1 FOR SHARE`, s.Organization, s.instance, self.Ref, self.Kind, s.revision, s.server).Scan(&s.grant)
		if e != nil && !errors.Is(e, sql.ErrNoRows) {
			return e
		}
	}
	return nil
}

func (s *metaScope) allowed(name string) bool {
	switch name {
	case "definition.update":
		return (s.target.Kind == "instance" || s.target.Kind == "agent") && (s.Role == "admin" || s.grant != "")
	case "agent.register", "access.grant":
		return s.Role == "admin" && s.target.Kind == "instance"
	case "access.revoke":
		return s.Role == "admin" && s.target.Kind == "grant"
	}
	return false
}

func (s *metaScope) validate(in metaRequest) error {
	for _, t := range s.tools {
		if t.Name != in.Operation.Name || t.UpstreamName != t.Name {
			continue
		}
		c := newCatalogCompiler()
		var spec struct {
			Profile struct {
				Operations map[string]struct{ Arguments string }
			} `json:"x-meta-profile"`
		}
		var doc map[string]any
		if json.Unmarshal(OpenAPI, &spec) != nil || json.Unmarshal(OpenAPI, &doc) != nil {
			return fail(503, "meta_contract_unavailable")
		}
		profile, ok := spec.Profile.Operations[t.Name]
		if !ok {
			return fail(403, "operation_not_published")
		}
		normalizeContractRegex(doc)
		c.AssertFormat()
		if c.AddResource("urn:eighti:profile", doc) != nil {
			return fail(503, "meta_contract_unavailable")
		}
		args, e := c.Compile("urn:eighti:profile" + profile.Arguments)
		if e != nil {
			return fail(503, "meta_contract_unavailable")
		}
		if args.Validate(in.Args) != nil {
			return fail(400, "invalid_meta_arguments")
		}
		if !localSchema(t.InputSchema) || c.AddResource("urn:eighti:meta", t.InputSchema) != nil {
			return fail(503, "invalid_meta_schema")
		}
		sch, e := c.Compile("urn:eighti:meta")
		if e != nil || sch.Validate(in.Args) != nil {
			return fail(400, "invalid_meta_arguments")
		}
		return nil
	}
	return fail(403, "operation_not_published")
}

func (s *metaScope) effect(ctx context.Context, in metaRequest) (metaRef, string, error) {
	bad := fail(400, "invalid_meta_arguments")
	nameOK := func(m map[string]any) bool {
		v, _ := m["displayName"].(string)
		return len(m) == 1 && strings.TrimSpace(v) != "" && len([]rune(v)) <= 80
	}
	switch in.Operation.Name {
	case "definition.update":
		if nameOK(in.Args) {
			return s.target, "update", nil
		}
	case "agent.register":
		ref, _ := in.Args["runtimeRef"].(string)
		sub, _ := in.Args["accountRef"].(string)
		def, _ := in.Args["definition"].(map[string]any)
		if len(in.Args) == 3 && catalogName(ref) && sub != s.service && sub != s.Subject && len(sub) > 0 && len(sub) <= 256 && nameOK(def) {
			var verified bool
			if e := s.tx.QueryRowContext(ctx, `SELECT EXISTS(SELECT FROM eighti.agent_sessions WHERE tenant=$1 AND subject=$2 AND expires_at>clock_timestamp())`, s.Organization, sub).Scan(&verified); e != nil || !verified {
				return metaRef{}, "", fail(403, "active_account_required")
			}
			return metaRef{"agent", ref}, "create", nil
		}
	case "access.grant":
		var g struct {
			Grantee, Resource metaRef
			Operation         metaTool
			ExpiresAt         time.Time
			Lifetime          string
		}
		raw, _ := json.Marshal(in.Args)
		if json.Unmarshal(raw, &g) != nil {
			return metaRef{}, "", bad
		}
		bounded := g.ExpiresAt.After(time.Now()) && g.ExpiresAt.Before(time.Now().Add(24*time.Hour))
		continuing := g.Lifetime == "untilRevoked"
		if (bounded || continuing) && g.Resource == g.Grantee && g.Resource.Kind == "agent" && g.Operation == (metaTool{s.server, s.revision, "definition.update"}) {
			var sub string
			if e := s.tx.QueryRowContext(ctx, `SELECT subject FROM eighti.meta_objects WHERE tenant=$1 AND instance_ref=$2 AND kind='agent' AND ref=$3 AND NOT revoked`, s.Organization, s.instance, g.Resource.Ref).Scan(&sub); e != nil || sub == s.Subject {
				return metaRef{}, "", fail(403, "invalid_grantee")
			}
			// Regranting after revocation must not revive plans referencing the old grant.
			if continuing {
				raw = append(raw, []byte(":"+s.version)...)
			}
			sum := sha256.Sum256(raw)
			return metaRef{"grant", "grant_" + hex.EncodeToString(sum[:])}, "grant", nil
		}
	case "access.revoke":
		if len(in.Args) == 0 {
			return s.target, "revoke", nil
		}
	}
	return metaRef{}, "", bad
}

func (s *metaScope) execute(ctx context.Context, in metaRequest, effect metaRef) error {
	raw, _ := json.Marshal(in.Args)
	switch in.Operation.Name {
	case "definition.update", "access.revoke":
		_, e := s.tx.ExecContext(ctx, `UPDATE eighti.meta_objects SET definition=definition||$1::jsonb,revoked=$2 WHERE tenant=$3 AND instance_ref=$4 AND kind=$5 AND ref=$6`, raw, in.Operation.Name == "access.revoke", s.Organization, s.instance, effect.Kind, effect.Ref)
		return e
	default:
		var subject, expiry any
		if effect.Kind == "agent" {
			subject = in.Args["accountRef"]
			raw, _ = json.Marshal(in.Args["definition"])
		} else {
			expiry = in.Args["expiresAt"]
		}
		res, e := s.tx.ExecContext(ctx, `INSERT INTO eighti.meta_objects(tenant,instance_ref,kind,ref,subject,definition,expires_at) VALUES($1,$2,$3,$4,$5,$6,$7::text::timestamptz) ON CONFLICT DO NOTHING`, s.Organization, s.instance, effect.Kind, effect.Ref, subject, raw, expiry)
		if e != nil {
			return e
		}
		if n, _ := res.RowsAffected(); n != 1 {
			return fail(409, "resource_conflict")
		}
		return nil
	}
}
