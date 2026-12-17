package eighti

import (
	"context"
	"crypto/sha256"
	"encoding/json"
	"errors"
	"fmt"
	"net/http"
	"os"
	"regexp"
	"testing"
	"time"
)

type worldLocalAuth struct{ token string }

func (a worldLocalAuth) Authenticate(_ context.Context, t string) (Principal, error) {
	if t != a.token {
		return Principal{}, errors.New("denied")
	}
	return Principal{"local-owner", "local", "operator"}, nil
}

// Isolated Chrome fixture. Only accepts a private Unix socket and a disposable DB.
func TestWorldLocal(t *testing.T) {
	sock := os.Getenv("WORLD_TEST_SOCKET")
	if sock == "" {
		t.Skip()
	}
	if !regexp.MustCompile(`^/tmp/eighti-universe[.][a-zA-Z0-9]+$`).MatchString(sock) {
		t.Fatal("invalid socket")
	}
	ctx := context.Background()
	r, e := Open(ctx, "host="+sock+" port=58742 dbname=world_lab")
	if e != nil {
		t.Fatal(e)
	}
	defer r.Close()
	a := worldLocalAuth{randomID("test_")}
	p, _ := a.Authenticate(ctx, a.token)
	db := r.s.db
	for _, table := range []string{"world_commands", "world_events", "agent_sessions"} {
		if _, e := db.Exec("DELETE FROM eighti." + table + " WHERE tenant='local'"); e != nil {
			t.Fatal(e)
		}
	}
	type job struct {
		input, trace string
		remaining    int
		paused       bool
		sum          [32]byte
	}
	workers := map[string]*WorldWorker{}
	jobs := map[string]*job{}
	for i := 1; i <= 24; i++ {
		ref := fmt.Sprintf("lab-%02d", i)
		_, e := db.Exec(`INSERT INTO eighti.agent_sessions(session_ref,tenant,subject,display_name,activity_category,reported_state,expires_at) VALUES(?,'local','local-owner',?,'digest','idle',now()+interval '1 hour')`, ref, fmt.Sprintf("Orbit %02d", i))
		if e != nil {
			t.Fatal(e)
		}
		workers[ref], e = r.BindWorldWorker(ctx, p, ref)
		if e != nil {
			t.Fatal(e)
		}
	}
	go func() {
		ticks := 0
		for range time.Tick(160 * time.Millisecond) {
			ticks++
			if ticks%300 == 0 {
				db.Exec("UPDATE eighti.agent_sessions SET heartbeat_at=now(),expires_at=now()+interval '1 hour' WHERE tenant='local'")
			}
			for ref, w := range workers {
				err := w.Step(ctx, func(id, action, input string) error {
					j := jobs[ref]
					bad := errors.New("invalid transition")
					defer func() {
						for _, target := range []string{ref, input} {
							if workers[target] == nil {
								continue
							}
							state := "idle"
							if task := jobs[target]; task != nil {
								state = "working"
								if task.paused {
									state = "waiting"
								}
							}
							db.Exec("UPDATE eighti.agent_sessions SET heartbeat_at=now(),reported_state=? WHERE tenant='local' AND session_ref=? AND reported_state<>?", state, target, state)
						}
					}()
					switch action {
					case "dispatch":
						if j != nil {
							return bad
						}
						jobs[ref] = &job{input, id, 120, false, sha256.Sum256([]byte(input))}
						return w.Emit(ctx, "message", id, map[string]int{"bytes": len(input)})
					case "pause", "resume":
						if j == nil || j.paused == (action == "pause") {
							return bad
						}
						j.paused = action == "pause"
						return w.Emit(ctx, action, j.trace, nil)
					case "cancel":
						if j == nil {
							return bad
						}
						delete(jobs, ref)
						return w.Emit(ctx, "cancelled", j.trace, nil)
					case "handoff":
						if j == nil || workers[input] == nil || jobs[input] != nil {
							return bad
						}
						jobs[input] = j
						delete(jobs, ref)
						return w.Emit(ctx, "handoff", j.trace, map[string]string{"target": input})
					case "stop":
						delete(jobs, ref)
						delete(workers, ref)
						_, err := db.Exec("DELETE FROM eighti.agent_sessions WHERE session_ref=? AND tenant='local'", ref)
						return err
					}
					return bad
				})
				if err != nil {
					fmt.Println(err)
				}
				if j := jobs[ref]; j != nil && !j.paused {
					for range 10000 {
						j.sum = sha256.Sum256(j.sum[:])
					}
					j.remaining--
					if j.remaining%6 == 0 {
						w.Emit(ctx, "tool.progress", j.trace, map[string]any{"tool": "sha256", "progress": 100 - j.remaining*100/120})
					}
					if j.remaining == 0 {
						w.Emit(ctx, "complete", j.trace, map[string]string{"digest": fmt.Sprintf("%x", j.sum)})
						delete(jobs, ref)
						db.Exec("UPDATE eighti.agent_sessions SET reported_state='idle' WHERE tenant='local' AND session_ref=?", ref)
					}
				}
			}
		}
	}()
	mux := http.NewServeMux()
	mux.Handle("/v1/", r.Handler(a))
	mux.HandleFunc("/local-session", func(w http.ResponseWriter, q *http.Request) {
		if q.Host != "127.0.0.1:8766" || q.Header.Get("Sec-Fetch-Site") != "same-origin" {
			w.WriteHeader(403)
			return
		}
		w.Header().Set("Cache-Control", "no-store")
		w.Header().Set("Content-Type", "application/json")
		json.NewEncoder(w).Encode(a.token)
	})
	mux.Handle("/", http.FileServer(http.Dir("../../site")))
	t.Fatal(http.ListenAndServe("127.0.0.1:8766", mux))
}
