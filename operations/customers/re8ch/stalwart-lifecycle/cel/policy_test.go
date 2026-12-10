package lifecycle

import (
	"encoding/json"
	"github.com/google/cel-go/cel"
	"github.com/google/cel-go/common/types"
	"os"
	"sigs.k8s.io/yaml"
	"strings"
	"testing"
)

func TestActualLifecycleCEL(t *testing.T) {
	raw, e := os.ReadFile("../bootstrap-candidate.yaml")
	if e != nil {
		t.Fatal(e)
	}
	var policy struct {
		Spec struct {
			Variables   []struct{ Name, Expression string }
			Validations []struct{ Expression string }
		}
	}
	if e = yaml.Unmarshal([]byte(strings.Split(string(raw), "\n---")[0]), &policy); e != nil {
		t.Fatal(e)
	}
	var lock struct{ Inventory, DeleteAllowlist []string }
	raw, e = os.ReadFile("../inventory-lock.json")
	if e != nil {
		t.Fatal(e)
	}
	if e = json.Unmarshal(raw, &lock); e != nil {
		t.Fatal(e)
	}
	env, e := cel.NewEnv(cel.Variable("request", cel.DynType), cel.Variable("object", cel.DynType), cel.Variable("oldObject", cel.DynType), cel.Variable("variables", cel.DynType))
	if e != nil {
		t.Fatal(e)
	}
	compile := func(expr string) cel.Program {
		a, issues := env.Compile(expr)
		if issues.Err() != nil {
			t.Fatal(issues.Err())
		}
		p, e := env.Program(a)
		if e != nil {
			t.Fatal(e)
		}
		return p
	}
	variable := compile(policy.Spec.Variables[0].Expression)
	programs := []cel.Program{}
	for _, v := range policy.Spec.Validations {
		programs = append(programs, compile(v.Expression))
	}
	allows := func(input map[string]any) bool {
		v, _, e := variable.Eval(input)
		if e != nil {
			return false
		}
		input["variables"] = map[string]any{"target": v.Value()}
		for _, p := range programs {
			r, _, e := p.Eval(input)
			if e != nil || r != types.True {
				return false
			}
		}
		return true
	}
	fixture := func(id, operation string) map[string]any {
		parts := strings.Split(id, "/")
		group := parts[0]
		if group == "core" {
			group = ""
		}
		meta := map[string]any{"name": parts[3], "namespace": parts[2], "uid": "approved-uid", "resourceVersion": "42", "annotations": map[string]any{"delivery.re8ch.com/release-id": "agent-runtime-domain-mail-system"}}
		obj := map[string]any{"metadata": meta}
		return map[string]any{"request": map[string]any{"resource": map[string]any{"group": group}, "kind": map[string]any{"kind": parts[1]}, "namespace": parts[2], "name": parts[3], "operation": operation, "subResource": "", "options": map[string]any{"preconditions": map[string]any{"uid": "approved-uid", "resourceVersion": "42"}}}, "object": obj, "oldObject": obj}
	}
	clone := func(v map[string]any) map[string]any {
		b, _ := json.Marshal(v)
		var x map[string]any
		json.Unmarshal(b, &x)
		return x
	}
	stops := map[string]bool{}
	for _, id := range lock.DeleteAllowlist {
		stops[id] = true
	}
	for _, id := range lock.Inventory {
		for _, op := range []string{"CREATE", "UPDATE", "DELETE"} {
			v := fixture(id, op)
			want := op != "DELETE" || stops[id]
			if allows(v) != want {
				t.Fatalf("reviewed %s %s", op, id)
			}
			bad := clone(v)
			bad["request"].(map[string]any)["name"] = "foreign"
			if allows(bad) {
				t.Fatal("foreign name")
			}
			bad = clone(v)
			bad["request"].(map[string]any)["subResource"] = "status"
			if allows(bad) {
				t.Fatal("subresource")
			}
			if op == "DELETE" && want {
				for _, mutation := range []string{"uid", "resourceVersion", "missing"} {
					bad = clone(v)
					req := bad["request"].(map[string]any)
					if mutation == "missing" {
						req["options"] = map[string]any{}
					} else {
						req["options"].(map[string]any)["preconditions"].(map[string]any)[mutation] = "replacement"
					}
					if allows(bad) {
						t.Fatal("unbound delete", mutation)
					}
				}
			}
			if op != "DELETE" {
				bad = clone(v)
				bad["object"].(map[string]any)["metadata"].(map[string]any)["annotations"] = map[string]any{}
				if allows(bad) {
					t.Fatal("unbound publisher")
				}
			}
		}
	}
	for _, kind := range []string{"Secret", "Namespace", "Role", "PersistentVolume"} {
		if allows(fixture("core/"+kind+"/mail-system/foreign", "CREATE")) {
			t.Fatal("foreign kind")
		}
	}
	state := fixture("core/ConfigMap/mail-system/ssa-state-agent-runtime-domain-mail-system", "UPDATE")
	if !allows(state) {
		t.Fatal("accepted state update")
	}
	state["request"].(map[string]any)["operation"] = "CREATE"
	if allows(state) {
		t.Fatal("state create")
	}
	state["request"].(map[string]any)["operation"] = "DELETE"
	if allows(state) {
		t.Fatal("state delete")
	}
}
