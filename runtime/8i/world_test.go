package eighti

import (
	"context"
	"fmt"
	"net/http/httptest"
	"os"
	"regexp"
	"strings"
	"testing"
)

func TestWorldAuthorizationAndDelivery(t *testing.T) {
	sock := os.Getenv("WORLD_CHECK_SOCKET")
	if !regexp.MustCompile(`^/tmp/eighti-universe[.][a-zA-Z0-9]+$`).MatchString(sock) {
		t.Skip("disposable socket required")
	}
	ctx := context.Background()
	r, err := Open(ctx, "host="+sock+" port=58742 dbname=world_check")
	if err != nil {
		t.Fatal(err)
	}
	defer r.Close()
	a := Principal{"owner", "worldcheck", "operator"}
	ref := randomID("lab_")
	auth := authFunc(func(_ context.Context, token string) (Principal, error) {
		p := a
		switch token {
		case "owner":
		case "viewer":
			p.Role = "viewer"
		case "foreign":
			p.Organization = "other"
		case "sibling":
			p.Subject = "other"
		default:
			return Principal{}, fmt.Errorf("denied")
		}
		return p, nil
	})
	h := r.Handler(auth)
	if _, err = r.s.db.Exec("INSERT INTO eighti.agent_sessions(session_ref,tenant,subject,display_name,activity_category,expires_at) VALUES(?,'worldcheck','owner','private','none',now()+interval '5 minutes')", ref); err != nil {
		t.Fatal(err)
	}
	w, err := r.BindWorldWorker(ctx, a, ref)
	if err != nil {
		t.Fatal(err)
	}
	call := func(token, path, body string, status int) string {
		method := "GET"
		if body != "" {
			method = "POST"
		}
		req := httptest.NewRequest(method, "/v1/world/"+path, strings.NewReader(body))
		req.Header.Set("Authorization", "Bearer "+token)
		out := httptest.NewRecorder()
		h.ServeHTTP(out, req)
		if out.Code != status {
			t.Fatalf("%s %s: %d %s", token, path, out.Code, out.Body.String())
		}
		return out.Body.String()
	}
	if strings.Contains(call("", "public", "", 200), "private") {
		t.Fatal("anonymous leak")
	}
	call("bad", "events", "", 401)
	for _, token := range []string{"sibling", "foreign"} {
		if strings.Contains(call(token, "history", "", 200), ref) {
			t.Fatal("private event leak")
		}
	}
	body := fmt.Sprintf(`{"id":"%s-aaaa-4111-8111-bbbbbbbbbbbb","ref":"%s","action":"dispatch","payload":"example"}`, randomID("")[:8], ref)
	call("viewer", "commands", body, 403)
	call("sibling", "commands", body, 409)
	call("foreign", "commands", body, 409)
	call("owner", "commands", body, 200)
	call("owner", "commands", body, 200)
	n := 0
	for range 2 {
		if err = w.Step(ctx, func(id, action, payload string) error { n++; return nil }); err != nil {
			t.Fatal(err)
		}
	}
	if n != 1 || !strings.Contains(call("owner", "history", "", 200), "applied") {
		t.Fatal("delivery or receipt failed")
	}
}
