package custody

import (
	"os"
	"path/filepath"
	"strings"
	"testing"
)

func TestSessionTargetAdmission(t *testing.T) {
	const single = `{"agentManaged":true,"organizationRef":"tenant","expectedEmail":"peer@example.invalid","userId":"11111111-1111-1111-1111-111111111111","runtimeUID":"22222222-2222-2222-2222-222222222222","providerSandboxId":"sandbox-a"}`
	const good = "[" + single + "]"
	const name = "agent-session-targets.json"
	other := strings.NewReplacer("peer", "other", "1", "3", "2", "4", "sandbox-a", "sandbox-b").Replace(single)
	if !validSessionTargets([]byte("[" + single + "," + other + "]")) {
		t.Fatal("distinct targets refused")
	}
	src, dst := projection(t)
	write := func(n, data string) {
		if err := os.WriteFile(filepath.Join(src, "generation", n), []byte(data), 0600); err != nil {
			t.Fatal(err)
		}
	}
	write("other", "fixture")
	for _, raw := range []string{"[]", good + good, "[" + single + "," + single + "]", "[" + single + "," + strings.Replace(other, "tenant", "another", 1) + "]", strings.Replace(good, "tenant", "admin", 1), strings.Replace(good, "true", "false", 1), strings.Replace(good, "{", `{"agentManaged":true,`, 1), strings.Replace(good, "{", `{"extra":"secret",`, 1)} {
		write(name, raw)
		if _, err := Prepare(src, dst, []string{"other", name}); err == nil || err.Error() != "invalid agent session targets" {
			t.Fatal("invalid projection admission")
		}
		if files, err := os.ReadDir(dst); err != nil || len(files) > 0 {
			t.Fatal("partial write")
		}
	}
	write(name, good)
	if n, err := Prepare(src, dst, []string{name}); err != nil || n != 1 {
		t.Fatal("target projection failed", err)
	}
}
