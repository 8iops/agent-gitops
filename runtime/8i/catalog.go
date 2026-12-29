package eighti

import (
	"context"
	"encoding/json"
)

// CatalogEntry preserves the authoritative published revision and schema bytes.
// It is discovery metadata, never a new authorization grant or proxy credential.
type CatalogEntry struct {
	ServerRef         string          `json:"serverRef"`
	OwnerOrganization string          `json:"ownerOrganization"`
	Revision          string          `json:"revision"`
	Sequence          int64           `json:"sequence"`
	ToolName          string          `json:"toolName"`
	InputSchema       json.RawMessage `json:"inputSchema"`
	Definition        json.RawMessage `json:"definition"`
}

func (r *Runtime) Catalog(ctx context.Context, org string) ([]CatalogEntry, error) {
	rows, e := r.s.db.QueryContext(ctx, `SELECT h.server_ref,h.owner_org,h.revision_ref,h.sequence,t->>'name',t->'inputSchema',t FROM eighti.catalog_heads h JOIN eighti.catalog_revisions v USING(owner_org,server_ref,revision_ref) JOIN eighti.catalog_audiences a USING(owner_org,server_ref,revision_ref) CROSS JOIN LATERAL jsonb_array_elements(v.tools) t WHERE a.audience_org=$1 AND h.active AND NOT v.revoked ORDER BY h.server_ref,h.sequence,t->>'name'`, org)
	if e != nil {
		return nil, e
	}
	defer rows.Close()
	out := []CatalogEntry{}
	for rows.Next() {
		var v CatalogEntry
		if e = rows.Scan(&v.ServerRef, &v.OwnerOrganization, &v.Revision, &v.Sequence, &v.ToolName, &v.InputSchema, &v.Definition); e != nil {
			return nil, e
		}
		out = append(out, v)
	}
	return append(out, r.installedEntries(org)...), rows.Err()
}
