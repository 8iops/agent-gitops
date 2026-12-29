package stalwart

import (
	"net/http"
	"sync/atomic"
	"testing"
)

func TestDirectoryJournalAndIsolation(t *testing.T) {
	for _, mode := range []string{"update", "cross-book", "stale", "revoked", "bad-readback", "no-op"} {
		t.Run(mode, func(t *testing.T) {
			var writes, reads atomic.Int32
			c, _ := collaborationFixture(t, func(w http.ResponseWriter, r *http.Request) {
				if collaborationSessionFixture(w, r) {
					return
				}
				method, args := collaborationDecodeCall(t, r)
				result := map[string]any{"state": "s"}
				switch method {
				case "AddressBook/get":
					result["list"] = []any{map[string]any{"id": "biz", "name": "Business", "myRights": map[string]bool{"mayWrite": true}}}
				case "ContactCard/get":
					if reads.Add(1) > 1 && mode == "stale" {
						result["state"] = "s2"
					}
					book := "biz"
					if mode == "cross-book" {
						book = "other"
					}
					email := "old@example.test"
					if mode == "no-op" || (writes.Load() > 0 && mode != "bad-readback") {
						email = "work@example.test"
					}
					result["list"] = []any{map[string]any{"id": "card", "addressBookIds": map[string]bool{book: true}, "name": map[string]string{"full": "Name"}, "emails": map[string]any{"work": map[string]string{"address": email}, "home": map[string]string{"address": "home@example.test"}}}}
				case "ContactCard/set":
					writes.Add(1)
					patch := collaborationMap(collaborationMap(args["update"])["card"])
					if args["ifInState"] != "s" || len(patch) != 2 || patch["name/full"] != "Name" || patch["emails/work/address"] != "work@example.test" {
						t.Error("unexpected patch")
					}
					result["updated"] = map[string]any{"card": nil}
				default:
					t.Error(method)
				}
				collaborationMethodResult(w, method, result)
			})
			j := newJournal()
			ctx := t.Context()
			in := request{Connection: "conn", Collection: "biz", ID: "card", Name: "Name", Email: "work@example.test"}
			if _, e := c.projectionPlan(ctx, j, "contacts.write", in); e == nil {
				t.Fatal("read-only accepted")
			}
			c.access.Scopes = append(c.access.Scopes, "contacts.write")
			p, e := c.projectionPlan(ctx, j, "contacts.write", in)
			if mode == "cross-book" {
				if e == nil {
					t.Fatal("cross-book accepted")
				}
				return
			}
			if e != nil {
				t.Fatal(e)
			}
			if mode == "revoked" {
				c.access.Revoked = true
			}
			apply := request{Connection: in.Connection, PlanHash: p.Hash, IdempotencyKey: "idempotency-key"}
			out, e := c.projectionApply(ctx, j, "contacts.write", apply)
			success := mode == "update" || mode == "no-op"
			if (e == nil) != success || success && out["verified"] != true {
				t.Fatal(out, e)
			}
			if _, e = c.projectionApply(ctx, j, "contacts.write", apply); e == nil {
				t.Fatal("replayed")
			}
			want := int32(0)
			if mode == "update" || mode == "bad-readback" {
				want = 1
			}
			if writes.Load() != want {
				t.Fatal("unexpected write count", writes.Load())
			}
		})
	}
}
