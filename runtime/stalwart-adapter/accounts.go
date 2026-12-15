package stalwart

import (
	"context"
	"regexp"
	"slices"
	"strings"
)

// Only an exact authorized domain can be queried. A provider filter alone
// isn't sufficient to establish ownership of any returned account.
func (a Admin) Accounts(ctx context.Context, domain string, position, limit int) (map[string]any, error) {
	if !a.ManagementScope || !slices.Contains(a.AllowedDomains, domain) {
		return nil, &OperationError{Status: 403, Code: "permission_denied", message: "account domain denied"}
	}
	if collaborationID(domain) != nil || position < 0 || position > 100000 || limit < 1 || limit > 50 {
		return nil, &OperationError{Status: 400, Code: "invalid_request", message: "invalid management domain or page"}
	}
	result, err := a.method(ctx, "Account", "query", map[string]any{"filter": map[string]any{"domainId": domain}, "position": position, "limit": limit})
	if err != nil {
		return nil, err
	}
	ids, ok := result["ids"].([]any)
	if !ok || len(ids) > limit {
		return nil, newOperationError("invalid account page")
	}
	seen := map[string]bool{}
	for _, raw := range ids {
		id, ok := raw.(string)
		if !ok || collaborationID(id) != nil || seen[id] {
			return nil, newOperationError("invalid account id")
		}
		seen[id] = true
	}
	out := []any{}
	if len(ids) > 0 {
		got, err := a.method(ctx, "Account", "get", map[string]any{"ids": ids, "properties": []string{"id", "name", "domainId", "@type", "emailAddress", "description"}})
		if err != nil {
			return nil, err
		}
		rows := collaborationItems(got)
		if len(rows) != len(ids) {
			return nil, newOperationError("incomplete account page")
		}
		for _, v := range rows {
			row := collaborationMap(v)
			id := collaborationString(row, "id")
			if !seen[id] || row["domainId"] != domain {
				return nil, newOperationError("account domain or id mismatch")
			}
			delete(seen, id)
			item := map[string]any{}
			for _, k := range []string{"id", "name", "domainId", "@type", "emailAddress", "description"} {
				if s, ok := row[k].(string); ok && len(s) <= 4096 {
					item[k] = s
				}
			}
			out = append(out, item)
		}
	}
	return map[string]any{"list": out, "position": position, "count": len(out)}, nil
}

var localName = regexp.MustCompile("^[a-z0-9._-]{1,64}$")
var aliasID = regexp.MustCompile("^[0-9]{1,10}$")

func validAliases(v any) bool {
	aliases, ok := v.(map[string]any)
	if !ok || len(aliases) > 100 {
		return false
	}
	names := map[string]bool{}
	for k, raw := range aliases {
		alias := collaborationMap(raw)
		name := collaborationString(alias, "name")
		if !aliasID.MatchString(k) || !localName.MatchString(name) || names[name] || collaborationID(collaborationString(alias, "domainId")) != nil {
			return false
		}
		names[name] = true
		if _, ok := alias["enabled"].(bool); !ok {
			return false
		}
		for field, value := range alias {
			switch field {
			case "name", "domainId", "enabled":
			case "description":
				if value != nil {
					if s, ok := value.(string); !ok || len(s) > 512 {
						return false
					}
				}
			default:
				return false
			}
		}
	}
	return true
}

func validMembers(v any) bool {
	members, ok := v.(map[string]any)
	if !ok || len(members) > 100 {
		return false
	}
	for id, on := range members {
		if collaborationID(id) != nil || on != true {
			return false
		}
	}
	return true
}

// Permission overrides have three states. Removing a local deny restores
// inheritance without granting a permission denied by the parent policy.
func loginPatch(value any, blocked bool) (map[string]any, error) {
	old := collaborationMap(value)
	if old["@type"] != "Inherit" && old["@type"] != "Merge" {
		return nil, newOperationError("custom policy cannot be edited")
	}
	next := map[string]any{"@type": "Merge"}
	for _, key := range []string{"enabledPermissions", "disabledPermissions"} {
		flags := map[string]any{}
		if old[key] != nil {
			source, ok := old[key].(map[string]any)
			if !ok {
				return nil, newOperationError("invalid permissions")
			}
			for k, v := range source {
				if v != true || strings.ContainsAny(k, "/\r\n") {
					return nil, newOperationError("invalid permission")
				}
				flags[k] = true
			}
		}
		if key == "enabledPermissions" && flags["authenticate"] == true {
			return nil, newOperationError("explicit authentication grant")
		}
		if key == "disabledPermissions" {
			if blocked {
				flags["authenticate"] = true
			} else {
				delete(flags, "authenticate")
			}
		}
		next[key] = flags
	}
	return next, nil
}

func (a Admin) accountPatch(ctx context.Context, row, patch map[string]any) (map[string]any, error) {
	out := map[string]any{}
	for key, value := range patch {
		switch key {
		case "aliases", "memberGroupIds", "loginBlocked", "locale", "timeZone":
			if row["@type"] != "User" || collaborationMap(row["roles"])["@type"] != "User" {
				return nil, newOperationError("ordinary user required")
			}
		default:
			out[key] = value
			continue
		}
		domain := collaborationString(row, "domainId")
		switch key {
		case "loginBlocked":
			next, err := loginPatch(row["permissions"], value.(bool))
			if err != nil {
				return nil, err
			}
			out["permissions"] = next
			continue
		case "aliases":
			for _, set := range []any{row[key], value} {
				if !validAliases(set) {
					return nil, newOperationError("incomplete aliases")
				}
				for _, entry := range collaborationMap(set) {
					if collaborationMap(entry)["domainId"] != domain {
						return nil, newOperationError("foreign alias domain")
					}
				}
			}
		case "memberGroupIds":
			if !validMembers(row[key]) {
				return nil, newOperationError("incomplete membership")
			}
			for _, set := range []any{row[key], value} {
				for group := range collaborationMap(set) {
					if collaborationMap(row[key])[group] == collaborationMap(value)[group] {
						continue
					}
					got, err := a.Read(ctx, "Account", group)
					if err != nil {
						return nil, err
					}
					items := collaborationItems(got)
					if len(items) != 1 || collaborationMap(items[0])["@type"] != "Group" || collaborationMap(items[0])["domainId"] != domain {
						return nil, newOperationError("invalid membership domain")
					}
				}
			}
		}
		out[key] = value
	}
	return out, nil
}

func localAliases(v any, domain string) bool {
	for _, alias := range collaborationMap(v) {
		if collaborationMap(alias)["domainId"] != domain {
			return false
		}
	}
	return true
}

// A partial projection must never be written back as a complete policy.
func safePermissions(raw any) (map[string]any, bool) {
	p := collaborationMap(raw)
	kind := collaborationString(p, "@type")
	if kind != "Inherit" && kind != "Merge" && kind != "Replace" {
		return nil, false
	}
	for k, v := range p {
		if k == "@type" {
			continue
		}
		if (k != "enabledPermissions" && k != "disabledPermissions") || kind == "Inherit" {
			return nil, false
		}
		flags, ok := v.(map[string]any)
		if !ok {
			return nil, false
		}
		for name, on := range flags {
			if on != true || len(name) > 128 || strings.ContainsAny(name, "/\r\n") {
				return nil, false
			}
		}
	}
	if kind != "Inherit" && (p["enabledPermissions"] == nil || p["disabledPermissions"] == nil) {
		return nil, false
	}
	return p, true
}
