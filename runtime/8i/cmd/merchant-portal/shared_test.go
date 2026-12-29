package main

import (
	"context"
	"encoding/json"
	"errors"
	"net/http"
	"testing"
)

func TestAccountA(t *testing.T) {
	p, err := newPortal(config{origin, "test", user, "re8ch-merchant", "meta:a,wed2c:a,jd:b"}, auth{}, func(string) http.RoundTripper {
		return route(func(r *http.Request) (*http.Response, error) {
			var args map[string]string
			if json.NewDecoder(r.Body).Decode(&args) != nil || args["platform"] != "wed2c" || r.URL.Hostname() != "merchant-meta-a.re8ch-merchant.svc.cluster.local" {
				t.Fatal("wrong destination")
			}
			return reply(`{"platform":"wed2c","workspace":"A","page":"orders","ready":"complete"}`), nil
		})
	})
	if err != nil || !p.shareAccountA() {
		t.Fatal(err)
	}
	a := p.targets["wed2c:a"]
	if a.control != p.targets["meta:a"].control || a.control == p.targets["jd:b"].control || p.operatorTarget("wed2c:legacy-a").control == a.control || p.targets["wed2c:legacy-a"] != nil {
		t.Fatal("isolation")
	}
	if _, err := a.agentCall(context.Background(), "open", "orders"); err != nil {
		t.Fatal(err)
	}
	p.targets["meta:a"].paused = true
	if _, err := a.agentCall(context.Background(), "observe", ""); !errors.Is(err, blocked) {
		t.Fatal("manual")
	}
	p = fixture(t, nil)
	p.targets["meta:a"] = p.targets["jd:a"]
	if p.shareAccountA() {
		t.Fatal("namespace drift")
	}
}
