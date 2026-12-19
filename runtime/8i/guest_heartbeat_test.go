//go:build linux || darwin

package eighti

import (
	"context"
	"crypto/sha256"
	"encoding/json"
	"fmt"
	"testing"
	"time"
)

const launch = "7b479e58-7194-4fa6-96a9-d5f115310528"

type heartbeatFake struct {
	e      RecoveryEvidence
	status map[string]any
	last   int64
	calls  int
}

func (f *heartbeatFake) Inspect(context.Context) (RecoveryEvidence, string, []byte, error) {
	b, err := json.Marshal(f.status)
	return f.e, launch, b, err
}
func (f *heartbeatFake) Reserve(_ context.Context, _ RecoveryEvidence, _ string, n int64, _ time.Time) error {
	if n <= f.last {
		return invalidHeartbeat
	}
	f.last = n
	return nil
}
func (f *heartbeatFake) RPC(_ context.Context, name string, v map[string]any) error {
	f.calls++
	if name != "record_agent_heartbeat" || v["p_agent_ref"] != "pilot" || v["p_event_id"] != "guest-"+launch+"-1" || len(v) != 8 {
		return invalidHeartbeat
	}
	return nil
}

func TestPrivateHeartbeat(t *testing.T) {
	now := time.Now().UTC()
	for _, test := range []string{"ok", "paused", "stale", "child", "launch", "session", "grant", "revoked", "probe", "agent", "fence", "sequence"} {
		t.Run(test, func(t *testing.T) {
			f := &heartbeatFake{e: recoverySample(now)}
			digest := func(v string) string { return fmt.Sprintf("%x", sha256.Sum256([]byte(v))) }
			h := map[string]any{"launchId": launch, "sequence": 1, "sessionIdSHA256": digest("session"), "grantSHA256": digest("grant")}
			children := map[string]any{}
			for j, n := range []string{"mcp_proxy.py", "model_relay.py", "isolated_runtime.py"} {
				children[n] = map[string]any{"pid": j + 3, "running": true}
			}
			f.status = map[string]any{"agentRef": "pilot", "runtimeUID": "runtime", "model": "model", "state": "listening", "appServerProof": "thread/loaded/list", "observedAt": now, "children": children, "heartbeat": h}
			switch test {
			case "paused":
				f.e.Inventory.State = "paused"
			case "stale":
				f.status["observedAt"] = now.Add(-20 * time.Second)
			case "child":
				delete(children, "isolated_runtime.py")
			case "launch":
				h["launchId"] = "different"
			case "session":
				h["sessionIdSHA256"] = digest("other")
			case "grant":
				h["grantSHA256"] = digest("other")
			case "revoked":
				f.e.Authority.SessionUntil = now
			case "probe":
				f.status["appServerProof"] = nil
			case "agent":
				f.status["agentRef"] = "other"
			case "fence":
				f.e.Fence.Exclusive = false
			case "sequence":
				h["sequence"] = 0
			}
			err := PublishGuestHeartbeat(context.Background(), f)
			if test == "ok" {
				if err != nil || PublishGuestHeartbeat(context.Background(), f) == nil || f.calls != 1 {
					t.Fatal(err, f.calls)
				}
			} else if err == nil || f.calls != 0 {
				t.Fatal("unexpected publication")
			}
		})
	}
}
