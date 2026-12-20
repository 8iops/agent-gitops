// Package catalogadapter projects the existing Bifurcate authority. It owns no
// catalog tables, publication state, provider credentials or business methods.
package catalogadapter

import (
	"bytes"
	"context"
	"crypto/sha256"
	"database/sql"
	"encoding/hex"
	"encoding/json"
	"errors"
	"net/http"
	"strings"
	"time"

	eighti "github.com/8iops/agent-gitops/runtime/8i"
)

type Entry struct {
	ServerRef          string         `json:"serverRef"`
	Owner              string         `json:"ownerOrganization"`
	Revision           string         `json:"revision"`
	State              string         `json:"state"`
	DefinitionSHA256   string         `json:"definitionSha256"`
	ActivationSequence int64          `json:"activationSequence"`
	Definition         map[string]any `json:"definition"`
}

type Snapshot struct {
	TenantRef string  `json:"tenantRef"`
	Revision  string  `json:"revision"`
	Backends  []Entry `json:"backends"`
}

type Reader struct{ DB *sql.DB }

func (r Reader) Snapshot(ctx context.Context, org string) (Snapshot, error) {
	out := Snapshot{TenantRef: org, Backends: []Entry{}}
	if r.DB == nil || org == "" {
		return out, errors.New("catalog authority unavailable")
	}
	// Read-only even if a mistakenly overprivileged connection is supplied. No
	// eighti.* or tenant_runtime.* fallback, and no global outbox claim/ack.
	tx, err := r.DB.BeginTx(ctx, &sql.TxOptions{ReadOnly: true})
	if err != nil {
		return out, err
	}
	defer tx.Rollback()
	rows, err := tx.QueryContext(ctx, `SELECT server_ref,owner_org_ref,slug,revision_ref,
	 activation_sequence,revision_definition,tool_name,input_schema,tool_definition,
	 definition_sha256,schema_sha256
	 FROM bifurcate.active_mcp_catalog WHERE audience_org_ref=$1
	 ORDER BY server_ref,activation_sequence,tool_name`, org)
	if err != nil {
		return out, err
	}
	byRevision := map[string]int{}
	names := map[string]bool{}
	for rows.Next() {
		var server, owner, slug, revision, name, definitionHash, schemaHash string
		var sequence int64
		var definitionRaw, schemaRaw, toolRaw []byte
		if err = rows.Scan(&server, &owner, &slug, &revision, &sequence, &definitionRaw, &name, &schemaRaw, &toolRaw, &definitionHash, &schemaHash); err != nil {
			break
		}
		if names[name] {
			err = errors.New("catalog tool name collision")
			break
		}
		names[name] = true
		key := server + "\x00" + revision
		index, exists := byRevision[key]
		if !exists {
			var definition map[string]any
			if err = decode(definitionRaw, &definition); err != nil {
				break
			}
			class, _ := definition["class"].(string)
			if owner == "admin" || !strings.HasPrefix(class, "integration.mcp.") {
				err = errors.New("protected publication requires its explicit migration")
				break
			}
			definition["serviceName"] = slug
			definition["audienceOrgRefs"] = []string{org}
			definition["tools"] = []any{}
			index = len(out.Backends)
			byRevision[key] = index
			out.Backends = append(out.Backends, Entry{ServerRef: server, Owner: owner, Revision: revision, State: "active", DefinitionSHA256: definitionHash, ActivationSequence: sequence, Definition: definition})
		}
		var tool map[string]any
		var schema any
		if err = decode(toolRaw, &tool); err != nil {
			break
		}
		if err = decode(schemaRaw, &schema); err != nil {
			break
		}
		if tool == nil || schema == nil {
			err = errors.New("invalid published descriptor")
			break
		}
		// Preserve annotations, outputSchema, upstreamName and future MCP fields.
		// The sealed view owns the name and schema, rather than caller input.
		tool["name"] = name
		tool["inputSchema"] = schema
		tool["sourceSchemaSha256"] = schemaHash
		d := out.Backends[index].Definition
		d["tools"] = append(d["tools"].([]any), tool)
	}
	rowErr := rows.Err()
	rows.Close()
	if err != nil {
		return Snapshot{}, err
	}
	if rowErr != nil {
		return Snapshot{}, rowErr
	}
	if err = tx.Commit(); err != nil {
		return Snapshot{}, err
	}
	raw, err := json.Marshal(out)
	if err != nil {
		return Snapshot{}, err
	}
	digest := sha256.Sum256(raw)
	out.Revision = "sha256:" + hex.EncodeToString(digest[:])
	return out, nil
}

func decode(raw []byte, value any) error {
	decoder := json.NewDecoder(bytes.NewReader(raw))
	decoder.UseNumber()
	return decoder.Decode(value)
}

type snapshotReader interface {
	Snapshot(context.Context, string) (Snapshot, error)
}

// Handler revalidates the current PG Identity organization on every read. It
// never accepts a service secret plus caller-supplied tenant/role as authority.
func Handler(reader snapshotReader, auth eighti.Authenticator) http.Handler {
	return http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		w.Header().Set("Cache-Control", "no-store")
		if r.URL.Path == "/livez" {
			w.WriteHeader(http.StatusNoContent)
			return
		}
		if r.URL.Path != "/internal/mcp/catalog" {
			http.NotFound(w, r)
			return
		}
		if r.Method != http.MethodGet {
			w.Header().Set("Allow", "GET")
			w.WriteHeader(405)
			return
		}
		ctx, cancel := context.WithTimeout(r.Context(), 5*time.Second)
		defer cancel()
		p, _, ok := activeIdentity(ctx, w, r, auth)
		if !ok {
			return
		}
		value, err := reader.Snapshot(ctx, p.Organization)
		if err != nil {
			write(w, 503, map[string]string{"error": "catalog_authority_unavailable"})
			return
		}
		w.Header().Set("ETag", `"`+value.Revision+`"`)
		write(w, 200, value)
	})
}

func write(w http.ResponseWriter, status int, value any) {
	w.Header().Set("Content-Type", "application/json")
	w.WriteHeader(status)
	_ = json.NewEncoder(w).Encode(value)
}

func activeIdentity(ctx context.Context, w http.ResponseWriter, r *http.Request, auth eighti.Authenticator) (eighti.Principal, string, bool) {
	token, ok := strings.CutPrefix(r.Header.Get("Authorization"), "Bearer ")
	if !ok || token == "" || len(token) > 16384 || auth == nil || len(r.Header.Values("Authorization")) != 1 {
		write(w, 401, map[string]string{"error": "authenticated_identity_required"})
		return eighti.Principal{}, "", false
	}

	p, err := auth.Authenticate(ctx, token)
	if err != nil || p.Subject == "" || p.Organization == "" {
		write(w, 401, map[string]string{"error": "identity_denied"})
		return eighti.Principal{}, "", false
	}
	if selected := r.Header.Get("X-RE8CH-Tenant"); len(r.Header.Values("X-RE8CH-Tenant")) > 1 || selected != "" && selected != p.Organization {
		write(w, 403, map[string]string{"error": "active_organization_mismatch"})
		return eighti.Principal{}, "", false
	}
	return p, token, true
}
