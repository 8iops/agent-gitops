package stalwart

import (
	"context"
	"crypto/sha256"
	"encoding/json"
	"fmt"
	"net/mail"
	"strings"
)

type collaborationProjection struct {
	Account, Kind, Capability, ID, Book, Name, Email string
}
type projectionObject map[string]any
type projectionResource struct {
	ID             string
	MyRights       struct{ MayReadItems, MayWrite bool }
	IsSubscribed   bool
	AddressBookIDs map[string]bool
	Name           *struct{ Full string }
	Emails         map[string]struct{ Address string }
}

func (p collaborationProjection) get(ctx context.Context, c *Client, kind, id string) (projectionResource, string, error) {
	ids := []string{}
	if id != "" {
		ids = append(ids, id)
	}
	args := projectionObject{"accountId": p.Account, "ids": ids}
	switch kind {
	case "Calendar":
		args["properties"] = []string{"id", "isSubscribed", "myRights"}
	case "AddressBook":
		args["properties"] = []string{"id", "myRights"}
	case "ContactCard":
		args["properties"] = []string{"id", "addressBookIds", "name", "emails"}
	}
	result, e := c.jmap(ctx, p.Capability, kind+"/get", args)
	if e != nil {
		return projectionResource{}, "", e
	}
	if kind != "ContactCard" {
		// Calendar and AddressBook names are strings, unlike JSContact structured names.
		for _, item := range collaborationItems(result) {
			delete(collaborationMap(item), "name")
		}
	}
	raw, _ := json.Marshal(result)
	var r struct {
		AccountID, State string
		List             []projectionResource
	}
	if json.Unmarshal(raw, &r) != nil || r.AccountID != p.Account || r.State == "" || len(r.List) != len(ids) || id != "" && r.List[0].ID != id {
		return projectionResource{}, "", newOperationError("resource inaccessible or state unavailable")
	}
	if id == "" {
		return projectionResource{}, r.State, nil
	}
	return r.List[0], r.State, nil
}
func (p collaborationProjection) matches(r projectionResource) bool {
	if p.Kind == "Calendar" {
		return r.IsSubscribed
	}
	return len(r.AddressBookIDs) == 1 && r.AddressBookIDs[p.Book] && r.Name != nil && r.Name.Full == p.Name && r.Emails["work"].Address == p.Email
}
func projectionFingerprint(parts ...any) string {
	b, _ := json.Marshal(parts)
	return fmt.Sprintf("%x", sha256.Sum256(b))
}

func (c *Client) projection(op string, in request) (collaborationProjection, error) {
	p := collaborationProjection{Account: c.access.AccountID, ID: in.ID}
	read := "calendar.read"
	switch op {
	case "calendar.subscribe":
		p.Kind, p.Capability = "Calendar", collaborationCalendars
		if in.ID == "" {
			return p, newOperationError("invalid resource id")
		}
	case "contacts.write":
		read = "contacts.read"
		p.Kind, p.Capability, p.Book, p.Name, p.Email = "ContactCard", collaborationContacts, in.Collection, in.Name, in.Email
		a, e := mail.ParseAddress(p.Email)
		if p.Book == "" || strings.TrimSpace(p.Name) == "" || e != nil || a.Address != p.Email {
			return p, newOperationError("invalid business contact")
		}
	default:
		return p, newOperationError("plan binding mismatch")
	}
	if e := c.require(read); e != nil {
		return p, e
	}
	return p, c.require(op)
}
func (c *Client) projectionPlan(ctx context.Context, j Journal, op string, in request) (Plan, error) {
	p, e := c.projection(op, in)
	if e != nil {
		return Plan{}, e
	}
	args, e := p.run(ctx, c, "")
	if e != nil {
		return Plan{}, e
	}
	if p.Kind == "ContactCard" {
		args["collection"] = p.Book
		args["name"] = p.Name
		args["email"] = p.Email
	}
	return c.plan(ctx, j, in.Connection, op, args)
}
func (c *Client) projectionApply(ctx context.Context, j Journal, op string, in request) (map[string]any, error) {
	if j == nil || in.IdempotencyKey == "" {
		return nil, newOperationError("durable journal and idempotency key required")
	}
	plan, e := j.Claim(ctx, in.PlanHash, in.IdempotencyKey, c.access.Tenant, c.access.Subject)
	if e != nil {
		return nil, &OperationError{Status: 409, Code: "claim_denied", message: "plan claim denied"}
	}
	state := collaborationString(plan.Arguments, "expectedState")
	if state == "" || plan.Operation != op || plan.Connection != in.Connection || plan.Account != c.access.AccountID {
		return nil, newOperationError("plan binding mismatch")
	}
	p, e := c.projection(op, request{ID: collaborationString(plan.Arguments, "id"), Collection: collaborationString(plan.Arguments, "collection"), Name: collaborationString(plan.Arguments, "name"), Email: collaborationString(plan.Arguments, "email")})
	if e != nil {
		return nil, e
	}
	out, e := p.run(ctx, c, state)
	if e != nil {
		_ = j.Finish(ctx, in.PlanHash, "outcome_unknown", nil)
		return nil, e
	}
	if e = j.Finish(ctx, in.PlanHash, "verified", out); e != nil {
		return nil, newOperationError("result journal unavailable")
	}
	return out, nil
}
func (p collaborationProjection) run(ctx context.Context, c *Client, expected string) (map[string]any, error) {
	if p.Kind == "ContactCard" {
		book, _, e := p.get(ctx, c, "AddressBook", p.Book)
		if e != nil {
			return nil, e
		}
		if !book.MyRights.MayWrite {
			return nil, newOperationError("address book is not writable")
		}
	}
	current, state, e := p.get(ctx, c, p.Kind, p.ID)
	if e != nil {
		return nil, e
	}
	if p.Kind == "Calendar" && !current.MyRights.MayReadItems {
		return nil, newOperationError("calendar not readable")
	}
	if p.Kind == "ContactCard" && p.ID != "" && (len(current.AddressBookIDs) != 1 || !current.AddressBookIDs[p.Book]) {
		return nil, newOperationError("contact outside selected address book")
	}
	if expected == "" {
		return projectionObject{"id": p.ID, "expectedState": state, "noOp": p.matches(current)}, nil
	}
	if state != expected {
		return nil, newOperationError("native state changed")
	}
	id := p.ID
	if !p.matches(current) {
		id, e = p.submit(ctx, c, current, state)
		if e != nil {
			return nil, e
		}
		actual, _, err := p.get(ctx, c, p.Kind, id)
		if err != nil || !p.matches(actual) {
			return nil, newOperationError("update readback differs")
		}
	}
	return projectionObject{"id": id, "verified": true, "noOp": p.matches(current)}, nil
}
func (p collaborationProjection) submit(ctx context.Context, c *Client, r projectionResource, state string) (string, error) {
	args := projectionObject{"accountId": p.Account, "ifInState": state}
	email := projectionObject{"address": p.Email, "contexts": projectionObject{"work": true}}
	name := projectionObject{"full": p.Name}
	switch {
	case p.Kind == "Calendar":
		args["update"] = projectionObject{p.ID: projectionObject{"isSubscribed": true}}
	case p.ID == "":
		args["create"] = projectionObject{"card": projectionObject{"@type": "Card", "version": "1.0", "uid": "urn:re8ch:" + projectionFingerprint(p.Account, p.Book, strings.ToLower(p.Email)), "addressBookIds": projectionObject{p.Book: true}, "name": name, "emails": projectionObject{"work": email}}}
	default:
		patch := projectionObject{}
		if r.Name == nil {
			patch["name"] = name
		} else {
			patch["name/full"] = p.Name
		}
		if r.Emails == nil {
			patch["emails"] = projectionObject{"work": email}
		} else if _, exists := r.Emails["work"]; exists {
			patch["emails/work/address"] = p.Email
		} else {
			patch["emails/work"] = email
		}
		args["update"] = projectionObject{p.ID: patch}
	}
	result, e := c.jmap(ctx, p.Capability, p.Kind+"/set", args)
	if e != nil {
		return "", e
	}
	raw, _ := json.Marshal(result)
	var out struct {
		AccountID string
		Created   map[string]projectionResource
		Updated   map[string]json.RawMessage
	}
	if json.Unmarshal(raw, &out) == nil && out.AccountID == p.Account {
		if p.ID == "" && out.Created["card"].ID != "" {
			return out.Created["card"].ID, nil
		}
		if _, ok := out.Updated[p.ID]; p.ID != "" && ok {
			return p.ID, nil
		}
	}
	return "", newOperationError("update readback unavailable")
}
