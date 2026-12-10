package stalwart

import (
	"context"
	"encoding/json"
	"errors"
	"strings"
	"time"
)

// CredentialRecord is metadata only. A record cannot be used to retrieve its
// secret through this API. Custody must enforce exact owner/account and expiry.
type CredentialRecord struct {
	Reference, Tenant, Subject, AccountID, ProviderID string
	Revoked                                           bool
}
type CredentialCustody interface {
	Describe(context.Context, string) (CredentialRecord, error)
	// Deposit receives a one-time provider-generated secret and stores it directly
	// in write-only custody. Neither result nor error may contain that secret.
	Deposit(context.Context, CredentialRecord, string, time.Time) (string, error)
	Probe(context.Context, string) error
	Activate(context.Context, string) error
	Revoke(context.Context, string) error
}

// CredentialManager is authorized separately from content and account admin.
// It exposes only a bounded SMTP submission profile, never arbitrary native
// permissions, passwords, impersonation or an account selection from the caller.
type CredentialManager struct {
	Client     *Client
	Custody    CredentialCustody
	Authorized bool
}

func (m CredentialManager) method(ctx context.Context, operation string, args map[string]any) (map[string]any, error) {
	if !m.Authorized || m.Client == nil || m.Custody == nil {
		return nil, &OperationError{403, "credential_management_denied", "credential management requires an owned custody binding"}
	}
	if operation != "get" && operation != "set" {
		return nil, newOperationError("unsupported management operation")
	}
	c := m.Client
	if c.access.Revoked || !c.access.ExpiresAt.After(time.Now()) {
		return nil, &OperationError{403, "credential_binding_expired", "credential binding expired or revoked"}
	}
	raw, _, err := c.request(ctx, "GET", "/jmap/session", nil, nil, 1<<20)
	if err != nil {
		return nil, err
	}
	var session collaborationSession
	if json.Unmarshal(raw, &session) != nil {
		return nil, newOperationError("invalid management session")
	}
	account, ok := session.Accounts[c.access.AccountID]
	if !ok {
		return nil, newOperationError("bound provider account is not accessible")
	}
	_, serverOK := session.Capabilities[managementCapability]
	_, accountOK := account.Capabilities[managementCapability]
	if !serverOK && !accountOK {
		return nil, newOperationError("management capability unavailable")
	}
	if _, err = c.sameOrigin(session.APIURL); err != nil || session.APIURL == "" {
		return nil, newOperationError("management origin rejected")
	}
	method := "x:AppPassword/" + operation
	payload, _ := json.Marshal(map[string]any{"accountId": c.access.AccountID, "using": []string{collaborationCore, managementCapability}, "methodCalls": []any{[]any{method, args, "credential"}}})
	raw, _, err = c.request(ctx, "POST", session.APIURL, payload, nil, 1<<20)
	if err != nil {
		return nil, err
	}
	var reply struct {
		Calls [][]json.RawMessage `json:"methodResponses"`
	}
	if json.Unmarshal(raw, &reply) != nil || len(reply.Calls) != 1 || len(reply.Calls[0]) != 3 {
		return nil, newOperationError("invalid management response")
	}
	var actual, tag string
	_ = json.Unmarshal(reply.Calls[0][0], &actual)
	_ = json.Unmarshal(reply.Calls[0][2], &tag)
	if actual != method || tag != "credential" {
		return nil, newOperationError("management operation rejected")
	}
	var result map[string]any
	if json.Unmarshal(reply.Calls[0][1], &result) != nil {
		return nil, newOperationError("invalid management result")
	}
	return result, nil
}
func (m CredentialManager) owned(ctx context.Context, ref string) (CredentialRecord, error) {
	if !m.Authorized || m.Client == nil || m.Custody == nil {
		return CredentialRecord{}, &OperationError{403, "credential_management_denied", "credential management unavailable"}
	}
	r, err := m.Custody.Describe(ctx, ref)
	if err != nil || r.Reference != ref || r.Tenant != m.Client.access.Tenant || r.Subject != m.Client.access.Subject || r.AccountID != m.Client.access.AccountID || r.ProviderID == "" {
		return CredentialRecord{}, &OperationError{403, "credential_denied", "credential reference is not owned"}
	}
	return r, nil
}
func (m CredentialManager) Plan(ctx context.Context, j Journal, connection, oldRef, operation string, expiresAt time.Time) (Plan, error) {
	if operation != "rotate" && operation != "revoke" {
		return Plan{}, newOperationError("unsupported management operation")
	}
	old, err := m.owned(ctx, oldRef)
	if err != nil {
		return Plan{}, err
	}
	if old.Revoked {
		return Plan{}, &OperationError{409, "credential_revoked", "credential already revoked"}
	}
	if operation == "rotate" && (!expiresAt.After(time.Now().Add(time.Minute)) || expiresAt.After(time.Now().Add(24*time.Hour))) {
		return Plan{}, &OperationError{400, "invalid_expiry", "credential expiry must be between one minute and one day"}
	}
	return m.Client.plan(ctx, j, connection, "credential."+operation, map[string]any{"oldReference": oldRef, "oldProviderId": old.ProviderID, "profile": "smtp-submit", "expiresAt": expiresAt.UTC().Format(time.RFC3339)})
}
func (m CredentialManager) revokeNative(ctx context.Context, j Journal, hash string, record CredentialRecord) error {
	current, err := m.method(ctx, "get", map[string]any{"ids": []string{record.ProviderID}, "properties": []string{"id", "description", "expiresAt"}})
	if err != nil {
		return err
	}
	rows, validList := current["list"].([]any)
	if !validList {
		return errors.New("invalid credential metadata readback")
	}
	if len(rows) == 0 {
		return m.Custody.Revoke(ctx, record.Reference)
	}
	state := collaborationString(current, "state")
	if state == "" || len(rows) != 1 || collaborationString(collaborationMap(rows[0]), "id") != record.ProviderID {
		return newOperationError("native mutation state required")
	}
	result, err := m.method(ctx, "set", map[string]any{"ifInState": state, "destroy": []string{record.ProviderID}})
	if err != nil {
		_ = j.Finish(ctx, hash, "outcome_unknown", nil)
		return &OperationError{409, "revocation_unknown", "native revocation outcome unknown"}
	}
	destroyed, ok := result["destroyed"].([]any)
	if !ok || len(destroyed) != 1 || destroyed[0] != record.ProviderID {
		return errors.New("native credential revocation not confirmed")
	}
	verified, err := m.method(ctx, "get", map[string]any{"ids": []string{record.ProviderID}, "properties": []string{"id"}})
	if err != nil {
		return errors.New("credential revocation readback unavailable")
	}
	rows, validList = verified["list"].([]any)
	if !validList || len(rows) != 0 {
		return errors.New("credential revocation readback unavailable")
	}
	if err = m.Custody.Revoke(ctx, record.Reference); err != nil {
		return errors.New("native revoked but custody revocation pending")
	}
	return nil
}
func (m CredentialManager) Apply(ctx context.Context, j Journal, connection, hash, key string) (map[string]any, error) {
	if j == nil || key == "" || !m.Authorized || m.Client == nil || m.Custody == nil {
		return nil, &OperationError{503, "credential_dependency_unavailable", "durable journal and authorized custody required"}
	}
	c := m.Client
	p, err := j.Claim(ctx, hash, key, c.access.Tenant, c.access.Subject)
	if err != nil {
		return nil, &OperationError{409, "claim_denied", "credential plan already claimed or invalid"}
	}
	if (p.Operation != "credential.rotate" && p.Operation != "credential.revoke") || p.Connection != connection || p.Account != c.access.AccountID {
		return nil, &OperationError{403, "credential_plan_denied", "credential plan binding mismatch"}
	}
	old, err := m.owned(ctx, collaborationString(p.Arguments, "oldReference"))
	if err != nil || old.ProviderID != collaborationString(p.Arguments, "oldProviderId") {
		return nil, &OperationError{403, "credential_denied", "credential source changed"}
	}
	if p.Operation == "credential.revoke" {
		if err = m.revokeNative(ctx, j, hash, old); err != nil {
			return nil, err
		}
		out := map[string]any{"status": "revoked", "credentialRef": old.Reference, "secretMaterialReturned": false}
		if err = j.Finish(ctx, hash, "verified", out); err != nil {
			return nil, errors.New("revocation journal unavailable")
		}
		return out, nil
	}
	if p.Arguments["profile"] != "smtp-submit" {
		return nil, &OperationError{403, "credential_profile_denied", "unsupported credential profile"}
	}
	expiry, err := time.Parse(time.RFC3339, collaborationString(p.Arguments, "expiresAt"))
	if err != nil || !expiry.After(time.Now()) || expiry.After(time.Now().Add(24*time.Hour)) {
		return nil, &OperationError{409, "credential_plan_expired", "credential expiry invalid"}
	}
	created, err := m.method(ctx, "set", map[string]any{"create": map[string]any{"replacement": map[string]any{"description": "8i managed SMTP submission", "expiresAt": expiry.UTC().Format(time.RFC3339), "permissions": map[string]any{"@type": "Replace", "permissions": map[string]any{"authenticate": true, "emailSend": true}}}}})
	if err != nil {
		_ = j.Finish(ctx, hash, "outcome_unknown", nil)
		return nil, &OperationError{409, "rotation_unknown", "credential creation outcome unknown; old credential retained"}
	}
	row := collaborationMap(collaborationMap(created["created"])["replacement"])
	id := collaborationString(row, "id")
	secret := collaborationString(row, "secret")
	if id == "" || !strings.HasPrefix(secret, "app_") {
		return nil, errors.New("provider did not return a usable one-time app credential")
	}
	ref, err := m.Custody.Deposit(ctx, CredentialRecord{Tenant: c.access.Tenant, Subject: c.access.Subject, AccountID: c.access.AccountID, ProviderID: id}, secret, expiry)
	// Secret is never copied into a plan, operation result or provider error.
	secret = ""
	delete(row, "secret")
	if err != nil || ref == "" {
		_ = j.Finish(ctx, hash, "outcome_unknown", map[string]any{"newProviderId": id})
		return nil, &OperationError{409, "custody_pending", "new credential custody unconfirmed; old credential retained"}
	}
	if err = j.Finish(ctx, hash, "draft_created", map[string]any{"newCredentialRef": ref, "newProviderId": id}); err != nil {
		return nil, errors.New("rotation journal unavailable; old credential retained")
	}
	newRecord, ownedErr := m.owned(ctx, ref)
	if ownedErr != nil || newRecord.ProviderID != id {
		return nil, &OperationError{409, "custody_binding_mismatch", "replacement custody binding unverified; old credential retained"}
	}
	if err = m.Custody.Probe(ctx, ref); err != nil {
		return nil, &OperationError{409, "credential_probe_failed", "replacement authentication unverified; old credential retained"}
	}
	if err = m.Custody.Activate(ctx, ref); err != nil {
		return nil, &OperationError{409, "credential_activation_pending", "replacement activation pending; old credential retained"}
	}
	if err = m.revokeNative(ctx, j, hash, old); err != nil {
		return nil, err
	}
	out := map[string]any{"status": "rotated", "credentialRef": ref, "oldCredentialRevoked": true, "secretMaterialReturned": false, "profile": "smtp-submit"}
	if err = j.Finish(ctx, hash, "verified", out); err != nil {
		return nil, errors.New("rotation final receipt unavailable")
	}
	return out, nil
}
