package eighti

import (
	"context"
	"encoding/json"
	"net/http"
	"net/http/httptest"
	"testing"
)

func TestDirectorySnapshot(t *testing.T) {
	s := httptest.NewTLSServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		var body map[string]string
		if r.Method != "POST" || r.URL.Path != "/identity/rest/v1/rpc/my_tenant_agent_directory" || r.Header.Get("Authorization") != "Bearer fixture" || json.NewDecoder(r.Body).Decode(&body) != nil || body["p_expected_tenant"] != "alpha" {
			t.Error("unexpected snapshot request")
		}
		w.Write([]byte(`[{"agent_ref":"native"},{"agent_ref":"legacy","display_name":"Public","private":"omit","heartbeat_at":null}]`))
	}))
	defer s.Close()
	a := &OIDC{IdentityRPC: true, resolver: s.URL + "/identity/rest/v1/rpc/my_tenant_runtime_contexts", client: s.Client()}
	ctx := directoryContext(context.Background(), a, "Bearer fixture")
	native := []map[string]any{{"agentRef": "native", "displayName": "Live"}}
	rows := directoryResult(ctx, "alpha", native)["agents"].([]map[string]any)
	if len(rows) != 2 || rows[0]["displayName"] != "Live" || rows[1]["displayName"] != "Public" || rows[1]["private"] != nil {
		t.Fatal("unsafe merge")
	}
	a.resolver = s.URL + "/custom"
	if directoryContext(context.Background(), a, "Bearer fixture").Value(directoryKey{}) != nil {
		t.Fatal("custom resolver enabled")
	}
	s.Close()
	if directoryResult(ctx, "alpha", native)["directoryPartial"] != true {
		t.Fatal("missing partial warning")
	}
}
