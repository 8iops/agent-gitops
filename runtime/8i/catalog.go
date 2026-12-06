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
	rows, e := r.s.db.QueryContext(ctx, `SELECT server_ref,owner_org_ref,revision_ref,activation_sequence,tool_name,input_schema,tool_definition FROM bifurcate.active_mcp_catalog WHERE audience_org_ref=$1 ORDER BY server_ref,activation_sequence,tool_name`, org)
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
	return out, rows.Err()
}
