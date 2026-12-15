package stalwart

import (
	"context"
	"crypto/sha256"
	"encoding/hex"
	"encoding/json"
	"reflect"
	"strings"
	"time"
)

// Journal is implemented by the product's durable store, never an in-process
// cache. Save is insert-only; Claim atomically checks hash, owner, expiry and
// idempotency, then persists outcome_unknown before returning authority. A claim
// must never be reissued after a crash. Finish records evidence, not replay.
type Journal interface {
	Save(context.Context, Plan) error
	Claim(context.Context, string, string, string, string) (Plan, error)
	Finish(context.Context, string, string, map[string]any) error
}
type Plan struct {
	Hash       string         `json:"planHash"`
	Tenant     string         `json:"tenant"`
	Subject    string         `json:"subject"`
	Connection string         `json:"connectionRef"`
	Account    string         `json:"accountId"`
	Operation  string         `json:"operation"`
	Arguments  map[string]any `json:"arguments"`
	ExpiresAt  time.Time      `json:"expiresAt"`
}

func (c *Client) plan(ctx context.Context, j Journal, connection, op string, args map[string]any) (Plan, error) {
	if j == nil {
		return Plan{}, newOperationError("durable mutation journal required")
	}
	p := Plan{Tenant: c.access.Tenant, Subject: c.access.Subject, Connection: connection, Account: c.access.AccountID, Operation: op, Arguments: args, ExpiresAt: time.Now().UTC().Add(10 * time.Minute)}
	raw, _ := json.Marshal(p)
	h := sha256.Sum256(raw)
	p.Hash = hex.EncodeToString(h[:])
	return p, j.Save(ctx, p)
}
func (c *Client) CalendarPlan(ctx context.Context, j Journal, connection, event, response string) (Plan, error) {
	native, err := c.CalendarResponsePlan(ctx, event, response)
	if err != nil {
		return Plan{}, err
	}
	return c.plan(ctx, j, connection, "calendar.respond", native)
}
func (c *Client) CalendarApply(ctx context.Context, j Journal, connection, hash, key string) (map[string]any, error) {
	if j == nil || key == "" {
		return nil, newOperationError("durable journal and idempotency key required")
	}
	p, err := j.Claim(ctx, hash, key, c.access.Tenant, c.access.Subject)
	if err != nil {
		return nil, &OperationError{Status: 409, Code: "claim_denied", message: "plan claim denied"}
	}
	if p.Operation != "calendar.respond" || p.Connection != connection || p.Account != c.access.AccountID {
		return nil, newOperationError("plan binding mismatch")
	}
	if err := c.require("calendar.respond"); err != nil {
		return nil, err
	}
	out, err := c.CalendarRespond(ctx, collaborationString(p.Arguments, "eventId"), collaborationString(p.Arguments, "response"), collaborationString(p.Arguments, "expectedState"), collaborationString(p.Arguments, "planHash"))
	if err != nil {
		_ = j.Finish(ctx, hash, "outcome_unknown", nil)
		return nil, newOperationError("calendar outcome unknown; inspect before retry")
	}
	if err = j.Finish(ctx, hash, "verified", out); err != nil {
		return nil, newOperationError("calendar result journal unavailable; inspect before retry")
	}
	return out, nil
}

var accountFields = []string{"id", "@type", "name", "domainId", "emailAddress", "aliases", "memberGroupIds", "locale", "timeZone", "roles", "permissions", "description", "createdAt", "quotas", "usedDiskQuota"}
var domainFields = []string{"id", "name", "enable", "description", "createdAt"}

const managementCapability = "urn:stalwart:jmap"

// Admin is configured with a dedicated management binding, not a user token.
// The resolver grants admin.manage only to an authenticated product admin.
type Admin struct {
	Data            *Client
	ManagementScope bool
	AllowedDomains  []string
}

func (a Admin) method(ctx context.Context, object, operation string, args map[string]any) (map[string]any, error) {
	if !a.ManagementScope || a.Data == nil {
		return nil, newOperationError("management authorization required")
	}
	if err := a.Data.require("admin.manage"); err != nil {
		return nil, err
	}
	if (object != "Account" && object != "Domain") || (operation != "get" && operation != "query" && operation != "set") {
		return nil, newOperationError("unsupported management operation")
	}
	raw, _, err := a.Data.request(ctx, "GET", "/jmap/session", nil, nil, 1<<20)
	if err != nil {
		return nil, err
	}
	var session collaborationSession
	if json.Unmarshal(raw, &session) != nil {
		return nil, newOperationError("invalid management session")
	}
	_, serverOK := session.Capabilities[managementCapability]
	account := session.Accounts[a.Data.access.AccountID]
	_, accountOK := account.Capabilities[managementCapability]
	if !serverOK && !accountOK {
		return nil, newOperationError("management capability unavailable")
	}
	if _, err = a.Data.sameOrigin(session.APIURL); err != nil || session.APIURL == "" {
		return nil, newOperationError("management origin rejected")
	}
	method := "x:" + object + "/" + operation
	payload, _ := json.Marshal(map[string]any{"using": []string{collaborationCore, managementCapability}, "methodCalls": []any{[]any{method, args, "admin"}}})
	raw, _, err = a.Data.request(ctx, "POST", session.APIURL, payload, nil, 1<<20)
	if err != nil {
		return nil, err
	}
	var response struct {
		Calls [][]json.RawMessage `json:"methodResponses"`
	}
	if json.Unmarshal(raw, &response) != nil || len(response.Calls) != 1 || len(response.Calls[0]) != 3 {
		return nil, newOperationError("invalid management response")
	}
	var actual, tag string
	if json.Unmarshal(response.Calls[0][0], &actual) != nil || json.Unmarshal(response.Calls[0][2], &tag) != nil || actual != method || tag != "admin" {
		return nil, newOperationError("management operation rejected")
	}
	var result map[string]any
	if json.Unmarshal(response.Calls[0][1], &result) != nil {
		return nil, newOperationError("invalid management result")
	}
	return result, nil
}
func (a Admin) Read(ctx context.Context, object, id string) (map[string]any, error) {
	if collaborationID(id) != nil || len(a.AllowedDomains) == 0 {
		return nil, newOperationError("bound management domain required")
	}
	allowed := func(domain string) bool {
		for _, v := range a.AllowedDomains {
			if domain == v {
				return true
			}
		}
		return false
	}
	if object == "Domain" && !allowed(id) {
		return nil, newOperationError("management domain denied")
	}
	fields := accountFields
	if object == "Domain" {
		fields = domainFields
	}
	result, err := a.method(ctx, object, "get", map[string]any{"ids": []string{id}, "properties": fields})
	if err != nil {
		return nil, err
	}
	for _, v := range collaborationItems(result) {
		row := collaborationMap(v)
		if collaborationString(row, "id") != id {
			return nil, newOperationError("management object mismatch")
		}
		if object == "Account" && !allowed(collaborationString(row, "domainId")) {
			return nil, newOperationError("account domain denied")
		}
	}
	projected := []any{}
	for _, value := range collaborationItems(result) {
		projected = append(projected, projectManagement(object, collaborationMap(value)))
	}
	out := map[string]any{"list": projected}
	if state, exists := result["state"]; exists {
		text, ok := state.(string)
		if !ok || len(text) == 0 || len(text) > 512 {
			return nil, newOperationError("invalid management result")
		}
		out["state"] = text
	}
	return out, nil
}
func projectManagement(object string, value map[string]any) map[string]any {
	fields := accountFields
	if object == "Domain" {
		fields = domainFields
	}
	out := map[string]any{}
	for _, key := range fields {
		raw, exists := value[key]
		if !exists {
			continue
		}
		switch key {
		case "roles":
			if v := collaborationString(collaborationMap(raw), "@type"); v == "User" || v == "Admin" || v == "Custom" {
				out[key] = map[string]any{"@type": v}
			}
		case "permissions":
			if policy, ok := safePermissions(raw); ok {
				out[key] = policy
			}
		case "aliases":
			if validAliases(raw) && localAliases(raw, collaborationString(value, "domainId")) {
				out[key] = raw
			}
		case "memberGroupIds":
			if validMembers(raw) {
				out[key] = raw
			}
		case "quotas":
			quotas := map[string]any{}
			for _, name := range []string{"maxDiskQuota", "maxEmails", "maxMailboxes", "maxCalendars", "maxCalendarEvents", "maxFiles", "maxFolders"} {
				if number, ok := collaborationMap(raw)[name].(float64); ok && number >= 0 && number <= 1<<53 && number == float64(int64(number)) {
					quotas[name] = number
				}
			}
			out[key] = quotas
		case "enable":
			if boolean, ok := raw.(bool); ok {
				out[key] = boolean
			}
		case "usedDiskQuota":
			if number, ok := raw.(float64); ok && number >= 0 && number <= 1<<53 && number == float64(int64(number)) {
				out[key] = number
			}
		default:
			if text, ok := raw.(string); ok && len(text) <= 4096 {
				out[key] = text
			}
		}
	}
	return out
}
func validateAdminPatch(object string, patch map[string]any) error {
	if object != "Account" && object != "Domain" {
		return newOperationError("unsupported object")
	}
	if len(patch) == 0 || len(patch) > 8 {
		return newOperationError("empty or oversized patch")
	}
	for key, value := range patch {
		if object == "Account" {
			switch key {
			case "loginBlocked":
				if _, ok := value.(bool); ok {
					continue
				}
			case "aliases":
				if validAliases(value) {
					continue
				}
			case "memberGroupIds":
				if validMembers(value) {
					continue
				}
			case "locale", "timeZone":
				if text, ok := value.(string); ok && len(text) > 0 && len(text) <= 100 && !strings.ContainsAny(text, "\r\n") {
					continue
				}
			}
		}
		if key == "description" {
			text, ok := value.(string)
			if !ok || len(text) > 512 {
				return newOperationError("invalid description")
			}
			continue
		}
		allowed := map[string]bool{"maxDiskQuota": true, "maxEmails": true, "maxMailboxes": true, "maxCalendars": true, "maxCalendarEvents": true, "maxFiles": true, "maxFolders": true}
		quota := strings.TrimPrefix(key, "quotas/")
		if object != "Account" || !strings.HasPrefix(key, "quotas/") || !allowed[quota] {
			return newOperationError("unsupported administrative field")
		}
		number, ok := value.(float64)
		if !ok || number < 1 || number > float64(1<<40) || number != float64(int64(number)) {
			return newOperationError("invalid quota")
		}
	}
	return nil
}

// Stalwart's registry get/set API has no client CAS state. A plan binds an
// approved field snapshot, checks it freshly before the single write, and
// verifies readback. An external writer can still race that read/write window.
func snapshotConsistency() map[string]any {
	return map[string]any{"mode": "snapshot-checked", "nativeCAS": false, "externalConcurrentWriterWindow": true}
}
func snapshotHash(value any) string {
	raw, _ := json.Marshal(value)
	sum := sha256.Sum256(raw)
	return hex.EncodeToString(sum[:])
}
func approvedSnapshot(object string, row, patch map[string]any) map[string]any {
	before := map[string]any{}
	for key := range patch {
		if key == "loginBlocked" {
			before[key] = row["permissions"]
			continue
		}
		if strings.HasPrefix(key, "quotas/") {
			before[key] = collaborationMap(row["quotas"])[strings.TrimPrefix(key, "quotas/")]
		} else {
			before[key] = row[key]
		}
	}
	return map[string]any{"object": object, "id": row["id"], "domainId": row["domainId"], "@type": row["@type"], "fields": before}
}
func (a Admin) Plan(ctx context.Context, j Journal, connection, object, id string, patch map[string]any) (Plan, error) {
	if err := validateAdminPatch(object, patch); err != nil {
		return Plan{}, err
	}
	read, err := a.Read(ctx, object, id)
	if err != nil {
		return Plan{}, err
	}
	items := collaborationItems(read)
	if len(items) != 1 {
		return Plan{}, newOperationError("management object missing")
	}
	row := collaborationMap(items[0])
	if quota, ok := patch["quotas/maxDiskQuota"].(float64); ok {
		used, valid := row["usedDiskQuota"].(float64)
		if !valid || used > quota {
			return Plan{}, newOperationError("disk quota below current use")
		}
	}
	if _, err := a.accountPatch(ctx, row, patch); err != nil {
		return Plan{}, err
	}
	snapshot := approvedSnapshot(object, row, patch)
	return a.Data.plan(ctx, j, connection, "admin.update", map[string]any{"object": object, "id": id, "patch": patch, "approvedSnapshot": snapshot, "snapshotHash": snapshotHash(snapshot), "consistency": snapshotConsistency()})
}
func (a Admin) Apply(ctx context.Context, j Journal, connection, hash, key string) (map[string]any, error) {
	if j == nil || key == "" || !a.ManagementScope || a.Data == nil {
		return nil, newOperationError("management journal required")
	}
	p, err := j.Claim(ctx, hash, key, a.Data.access.Tenant, a.Data.access.Subject)
	if err != nil {
		return nil, &OperationError{Status: 409, Code: "claim_denied", message: "plan claim denied"}
	}
	object, id := collaborationString(p.Arguments, "object"), collaborationString(p.Arguments, "id")
	patch := collaborationMap(p.Arguments["patch"])
	if p.Operation != "admin.update" || p.Connection != connection || p.Account != a.Data.access.AccountID || validateAdminPatch(object, patch) != nil {
		return nil, newOperationError("management plan mismatch")
	}
	current, err := a.Read(ctx, object, id)
	if err != nil {
		return nil, err
	}
	items := collaborationItems(current)
	if len(items) != 1 || collaborationString(collaborationMap(p.Arguments["consistency"]), "mode") != "snapshot-checked" || snapshotHash(approvedSnapshot(object, collaborationMap(items[0]), patch)) != collaborationString(p.Arguments, "snapshotHash") {
		_ = j.Finish(ctx, hash, "stale", nil)
		return nil, &OperationError{Status: 409, Code: "plan_stale", message: "approved provider fields changed"}
	}
	if quota, ok := patch["quotas/maxDiskQuota"].(float64); ok {
		used, valid := collaborationMap(items[0])["usedDiskQuota"].(float64)
		if !valid || used > quota {
			_ = j.Finish(ctx, hash, "stale", nil)
			return nil, &OperationError{Status: 409, Code: "plan_stale", message: "quota use changed"}
		}
	}
	native, err := a.accountPatch(ctx, collaborationMap(items[0]), patch)
	if err != nil {
		return nil, err
	}
	result, err := a.method(ctx, object, "set", map[string]any{"update": map[string]any{id: native}})
	if err != nil {
		_ = j.Finish(ctx, hash, "outcome_unknown", nil)
		return nil, newOperationError("management outcome unknown; inspect before retry")
	}
	if _, ok := collaborationMap(result["updated"])[id]; !ok {
		_ = j.Finish(ctx, hash, "rejected", nil)
		return nil, newOperationError("provider rejected update")
	}
	after, err := a.Read(ctx, object, id)
	if err != nil {
		_ = j.Finish(ctx, hash, "outcome_unknown", nil)
		return nil, newOperationError("update readback unavailable")
	}
	values := collaborationItems(after)
	if len(values) != 1 {
		return nil, newOperationError("update readback missing")
	}
	row := collaborationMap(values[0])
	for k, want := range native {
		var actual any
		if strings.HasPrefix(k, "quotas/") {
			actual = collaborationMap(row["quotas"])[strings.TrimPrefix(k, "quotas/")]
		} else {
			actual = row[k]
		}
		if !reflect.DeepEqual(actual, want) {
			_ = j.Finish(ctx, hash, "readback_mismatch", nil)
			return nil, newOperationError("update readback differs")
		}
	}
	out := map[string]any{"status": "verified", "object": object, "id": id, "planHash": hash, "consistency": snapshotConsistency()}
	if err = j.Finish(ctx, hash, "verified", out); err != nil {
		return nil, newOperationError("result journal unavailable")
	}
	return out, nil
}

const submissionCapability = "urn:ietf:params:jmap:submission"

type Address struct {
	Email string `json:"email"`
	Name  string `json:"name,omitempty"`
}
type Mail struct {
	From    string    `json:"from"`
	To      []Address `json:"to"`
	Subject string    `json:"subject"`
	Text    string    `json:"text"`
}

func (c *Client) MailPlan(ctx context.Context, j Journal, connection string, mail Mail) (Plan, error) {
	if err := c.require("mail.send"); err != nil {
		return Plan{}, err
	}
	if len(mail.To) < 1 || len(mail.To) > 50 || mail.From == "" || strings.ContainsAny(mail.From, "\r\n\x00") || len(mail.Subject) > 998 || strings.ContainsAny(mail.Subject, "\r\n\x00") || len(mail.Text) > 256<<10 {
		return Plan{}, newOperationError("invalid bounded mail")
	}
	for _, to := range mail.To {
		if !strings.Contains(to.Email, "@") || strings.ContainsAny(to.Email, "\r\n\x00") || len(to.Email) > 254 || len(to.Name) > 200 {
			return Plan{}, newOperationError("invalid recipient")
		}
	}
	ids, err := c.jmap(ctx, submissionCapability, "Identity/get", map[string]any{"properties": []string{"id", "email", "mayDelete"}})
	if err != nil {
		return Plan{}, err
	}
	identityID := ""
	for _, v := range collaborationItems(ids) {
		row := collaborationMap(v)
		if collaborationString(row, "email") == mail.From {
			identityID = collaborationString(row, "id")
		}
	}
	if identityID == "" {
		return Plan{}, newOperationError("bound sender identity required")
	}
	boxes, err := c.jmap(ctx, collaborationMail, "Mailbox/get", map[string]any{"properties": []string{"id", "role", "myRights"}})
	if err != nil {
		return Plan{}, err
	}
	draft := ""
	for _, v := range collaborationItems(boxes) {
		row := collaborationMap(v)
		rights := collaborationMap(row["myRights"])
		if collaborationString(row, "role") == "drafts" && rights["mayAddItems"] == true {
			draft = collaborationString(row, "id")
		}
	}
	if draft == "" {
		return Plan{}, newOperationError("writable drafts mailbox required")
	}
	raw, _ := json.Marshal(mail)
	var content map[string]any
	_ = json.Unmarshal(raw, &content)
	return c.plan(ctx, j, connection, "mail.send", map[string]any{"mail": content, "identityId": identityID, "draftMailboxId": draft})
}
func (c *Client) MailApply(ctx context.Context, j Journal, connection, hash, key string) (map[string]any, error) {
	if j == nil || key == "" {
		return nil, newOperationError("durable journal required")
	}
	if err := c.require("mail.send"); err != nil {
		return nil, err
	}
	p, err := j.Claim(ctx, hash, key, c.access.Tenant, c.access.Subject)
	if err != nil {
		return nil, &OperationError{Status: 409, Code: "claim_denied", message: "plan claim denied"}
	}
	if p.Operation != "mail.send" || p.Connection != connection || p.Account != c.access.AccountID {
		return nil, newOperationError("mail plan mismatch")
	}
	mail := collaborationMap(p.Arguments["mail"])
	message := map[string]any{"mailboxIds": map[string]any{collaborationString(p.Arguments, "draftMailboxId"): true}, "keywords": map[string]any{"$draft": true}, "from": []any{map[string]any{"email": mail["from"]}}, "to": mail["to"], "subject": mail["subject"], "bodyValues": map[string]any{"text": map[string]any{"value": mail["text"], "isTruncated": false}}, "textBody": []any{map[string]any{"partId": "text", "type": "text/plain"}}}
	created, err := c.jmap(ctx, collaborationMail, "Email/set", map[string]any{"create": map[string]any{"message": message}})
	if err != nil {
		_ = j.Finish(ctx, hash, "outcome_unknown", nil)
		return nil, newOperationError("draft creation outcome unknown; do not replay")
	}
	emailID := collaborationString(collaborationMap(collaborationMap(created["created"])["message"]), "id")
	if emailID == "" {
		_ = j.Finish(ctx, hash, "rejected", nil)
		return nil, newOperationError("draft not confirmed")
	}
	// Persist native draft evidence before the non-idempotent submission call.
	if err = j.Finish(ctx, hash, "draft_created", map[string]any{"emailId": emailID}); err != nil {
		return nil, newOperationError("draft journal unavailable; do not submit or replay")
	}
	submission, err := c.jmap(ctx, submissionCapability, "EmailSubmission/set", map[string]any{"create": map[string]any{"submission": map[string]any{"identityId": p.Arguments["identityId"], "emailId": emailID}}})
	if err != nil {
		_ = j.Finish(ctx, hash, "outcome_unknown", map[string]any{"emailId": emailID})
		return nil, newOperationError("submission outcome unknown; inspect native state before retry")
	}
	subID := collaborationString(collaborationMap(collaborationMap(submission["created"])["submission"]), "id")
	if subID == "" {
		_ = j.Finish(ctx, hash, "rejected", map[string]any{"emailId": emailID})
		return nil, newOperationError("submission not confirmed")
	}
	out := map[string]any{"status": "submitted", "emailId": emailID, "submissionId": subID, "deliveryVerified": false}
	if err = j.Finish(ctx, hash, "submitted", out); err != nil {
		return nil, newOperationError("submission receipt unavailable; inspect before retry")
	}
	return out, nil
}

// ProvisionPlan creates only a credential-free ordinary User under an existing
// authorized domain. Login provisioning stays with the customer's IdP/SCIM or
// write-only credential custody; no role/password/permission fields are accepted.
func (a Admin) ProvisionPlan(ctx context.Context, j Journal, connection, domainID, name, description string) (Plan, error) {
	if collaborationID(domainID) != nil || len(name) < 1 || len(name) > 64 || len(description) > 512 {
		return Plan{}, newOperationError("invalid account request")
	}
	for _, c := range name {
		if !(c >= 'a' && c <= 'z' || c >= '0' && c <= '9' || strings.ContainsRune("._-", c)) {
			return Plan{}, newOperationError("invalid local account name")
		}
	}
	domain, err := a.Read(ctx, "Domain", domainID)
	if err != nil || len(collaborationItems(domain)) != 1 {
		return Plan{}, newOperationError("authorized domain unavailable")
	}
	found, err := a.method(ctx, "Account", "query", map[string]any{"filter": map[string]any{"name": name, "domainId": domainID}, "limit": 2})
	if err != nil {
		return Plan{}, err
	}
	if ids, ok := found["ids"].([]any); !ok || len(ids) != 0 {
		return Plan{}, newOperationError("account already exists or ambiguous query")
	}
	rows := collaborationItems(domain)
	if len(rows) != 1 {
		return Plan{}, newOperationError("authorized domain unavailable")
	}
	return a.Data.plan(ctx, j, connection, "admin.provision", map[string]any{"name": name, "domainId": domainID, "description": description, "domainSnapshotHash": snapshotHash(rows[0]), "consistency": snapshotConsistency()})
}
func (a Admin) ProvisionApply(ctx context.Context, j Journal, connection, hash, key string) (map[string]any, error) {
	if j == nil || key == "" || !a.ManagementScope || a.Data == nil {
		return nil, newOperationError("management journal required")
	}
	p, err := j.Claim(ctx, hash, key, a.Data.access.Tenant, a.Data.access.Subject)
	if err != nil {
		return nil, &OperationError{Status: 409, Code: "claim_denied", message: "plan claim denied"}
	}
	if p.Operation != "admin.provision" || p.Connection != connection || p.Account != a.Data.access.AccountID {
		return nil, newOperationError("provision plan mismatch")
	}
	domain, err := a.Read(ctx, "Domain", collaborationString(p.Arguments, "domainId"))
	if err != nil {
		return nil, err
	}
	rows := collaborationItems(domain)
	if len(rows) != 1 || collaborationString(collaborationMap(p.Arguments["consistency"]), "mode") != "snapshot-checked" || snapshotHash(rows[0]) != collaborationString(p.Arguments, "domainSnapshotHash") {
		_ = j.Finish(ctx, hash, "stale", nil)
		return nil, &OperationError{Status: 409, Code: "plan_stale", message: "approved domain changed"}
	}
	found, err := a.method(ctx, "Account", "query", map[string]any{"filter": map[string]any{"name": p.Arguments["name"], "domainId": p.Arguments["domainId"]}, "limit": 2})
	if err != nil {
		return nil, err
	}
	ids, ok := found["ids"].([]any)
	if !ok || len(ids) != 0 {
		_ = j.Finish(ctx, hash, "stale", nil)
		return nil, &OperationError{Status: 409, Code: "plan_stale", message: "account name no longer available"}
	}
	object := map[string]any{"@type": "User", "name": p.Arguments["name"], "domainId": p.Arguments["domainId"], "description": p.Arguments["description"]}
	result, err := a.method(ctx, "Account", "set", map[string]any{"create": map[string]any{"user": object}})
	if err != nil {
		_ = j.Finish(ctx, hash, "outcome_unknown", nil)
		return nil, newOperationError("provision outcome unknown; inspect before retry")
	}
	id := collaborationString(collaborationMap(collaborationMap(result["created"])["user"]), "id")
	if id == "" {
		_ = j.Finish(ctx, hash, "rejected", nil)
		return nil, newOperationError("account creation rejected")
	}
	read, err := a.Read(ctx, "Account", id)
	if err != nil {
		_ = j.Finish(ctx, hash, "outcome_unknown", map[string]any{"id": id})
		return nil, newOperationError("account created; readback unavailable")
	}
	items := collaborationItems(read)
	if len(items) != 1 {
		return nil, newOperationError("account readback missing")
	}
	row := collaborationMap(items[0])
	if row["name"] != object["name"] || row["domainId"] != object["domainId"] {
		_ = j.Finish(ctx, hash, "readback_mismatch", map[string]any{"id": id})
		return nil, newOperationError("account readback differs")
	}
	out := map[string]any{"status": "verified", "id": id, "credentialsProvisioned": false, "loginVerified": false, "consistency": snapshotConsistency()}
	if err = j.Finish(ctx, hash, "verified", out); err != nil {
		return nil, newOperationError("provision journal unavailable")
	}
	return out, nil
}
