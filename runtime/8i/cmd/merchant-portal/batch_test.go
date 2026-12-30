package main

import (
	"context"
	"encoding/json"
	"fmt"
	"net/http"
	"strings"
	"sync/atomic"
	"testing"
	"time"
)

func TestBatchScopeAndHealth(t *testing.T) {
	var count atomic.Int32
	p := fixture(t, func(r *http.Request) (*http.Response, error) {
		count.Add(1)
		if r.URL.Path != "/agent/observe" || r.Method != "POST" {
			t.Error("unexpected action")
		}
		if strings.HasPrefix(r.URL.Host, "merchant-jd-") {
			return nil, failed
		}
		return reply(`{"workspace":"A","platform":"wed2c","ready":"complete","page":"home","health":"challenge","url":"sensitive"}`), nil
	})
	p.targets["wed2c:b"].paused = true
	h := p.handler()
	for _, args := range []string{`{"workspaces":["wed2c:a","other:a"]}`, `{"workspaces":["wed2c:a","wed2c:a"]}`, `{"workspaces":[]}`, `{"url":"other"}`} {
		rpc(h, "batch_status", args)
	}
	if count.Load() != 0 {
		t.Fatal("invalid batch reached controller")
	}
	w := rpc(h, "batch_status", "{}")
	var response struct {
		Result struct {
			StructuredContent struct {
				Workspaces []struct{ Workspace, Status, Health string }
			}
		}
	}
	if json.Unmarshal(w.Body.Bytes(), &response) != nil || strings.Contains(w.Body.String(), "sensitive") {
		t.Fatal("invalid batch output")
	}
	rows := response.Result.StructuredContent.Workspaces
	if len(rows) != 3 || count.Load() != 2 || rows[0].Status != "observed" || rows[0].Health != "challenge" || rows[1].Status != "skipped" || rows[2].Status != "unavailable" {
		t.Fatalf("wrong rows: %+v", rows)
	}
	if w := rpc(h, "batch_status", `{"workspaces":["wed2c:a"]}`); strings.Contains(w.Body.String(), "jd:a") || count.Load() != 3 {
		t.Fatal("scope")
	}
}

func TestObservationHealth(t *testing.T) {
	for _, health := range []string{"network_error", "challenge", "login", "loading", "unknown", "ready", "", "sensitive"} {
		p := fixture(t, func(*http.Request) (*http.Response, error) {
			return reply(fmt.Sprintf(`{"workspace":"A","platform":"wed2c","page":"home","ready":"complete","health":%q}`, health)), nil
		})
		row, err := p.targets["wed2c:a"].agentCall(context.Background(), "observe", "")
		want := health
		if want == "" || want == "sensitive" {
			want = "unknown"
		}
		if err != nil || row["health"] != want {
			t.Fatal("health", health, row)
		}
	}
}

func TestBatchBounded(t *testing.T) {
	var active atomic.Int32
	started := make(chan struct{}, 6)
	release := make(chan struct{})
	p := fixture(t, func(r *http.Request) (*http.Response, error) {
		if active.Add(1) > 3 {
			t.Error("too many probes")
		}
		defer active.Add(-1)
		started <- struct{}{}
		if strings.HasPrefix(r.URL.Host, "merchant-jd-") {
			<-r.Context().Done()
			return nil, r.Context().Err()
		}
		<-release
		return nil, failed
	})
	for _, key := range []string{"x", "y", "z"} {
		p.targets[key] = &workspace{control: &control{}, client: p.targets["wed2c:a"].client, host: "https://example.org"}
	}
	done := make(chan []map[string]any, 2)
	run := func(labels []string) { done <- p.batchStatus(context.Background(), labels, 500*time.Millisecond) }
	go run(p.labels)
	for range 3 {
		select {
		case <-started:
		case <-time.After(time.Second):
			t.Fatal("no concurrency")
		}
	}
	go run([]string{"x", "y", "z"})
	close(release)
	var timedOut int
	for range 2 {
		for _, row := range <-done {
			if row["status"] == "timeout" && row["workspace"] == "jd:a" {
				timedOut++
			}
		}
	}
	if timedOut != 1 || len(started) != 3 {
		t.Fatal("timeout or dropped probe")
	}
}
