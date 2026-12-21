package main

import (
	"crypto/sha256"
	"encoding/json"
	"fmt"
	"os"
	"path/filepath"
	"strings"
	"testing"
	"time"
)

func fixture() (grant, request) {
	g := grant{identity{false, "town-test-host", "aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaaaaaa", "bbbbbbbb-bbbb-bbbb-bbbb-bbbbbbbbbbbb", strings.Repeat("c", 32)}, "re8ch", "running", "restricted", "gpt-5.6-sol", time.Now().UTC().Add(time.Hour)}
	return g, request{g.identity, g.Model, g.Cutoff}
}

func TestPreflight(t *testing.T) {
	g, r := fixture()
	for _, name := range []string{"town-test-host", "town-test-courier", "town-test-scout"} {
		g.AgentRef = name
		r.AgentRef = name
		if validate(g, r, time.Now()) != nil {
			t.Fatal(name)
		}
	}
	for _, change := range []func(*grant){
		func(g *grant) { g.AgentRef = "centurion-aurora" },
		func(g *grant) { g.UserID = g.RuntimeUID },
		func(g *grant) { g.SandboxID = strings.Repeat("d", 32) },
		func(g *grant) { g.State = "paused" },
		func(g *grant) { g.Tenant = "admin" },
		func(g *grant) { g.Cutoff = time.Now() },
		func(g *grant) { g.Model = "other" },
	} {
		x := g
		change(&x)
		if validate(x, r, time.Now()) == nil {
			t.Fatal("accepted mismatch")
		}
	}
}

func TestPlacement(t *testing.T) {
	relay := filepath.Join("agent-tools", "github-socket")
	old := relayDigest
	defer func() { relayDigest = old }()
	relayDigest = fmt.Sprintf("%x", sha256.Sum256([]byte(relay)))
	original := hashes
	defer func() { hashes = original }()
	base := t.TempDir()
	stage := filepath.Join(base, ".town-incoming")
	write := func(path string, data []byte) {
		t.Helper()
		if err := os.MkdirAll(filepath.Dir(path), 0755); err != nil {
			t.Fatal(err)
		}
		if err := os.WriteFile(path, data, 0600); err != nil {
			t.Fatal(err)
		}
	}
	g, r := fixture()
	a, _ := json.Marshal(g)
	b, _ := json.Marshal(r)
	write(filepath.Join(base, ".town-authority.json"), a)
	write(filepath.Join(stage, "request.json"), b)
	write(filepath.Join(stage, relay), []byte(relay))
	hashes = ""
	for _, line := range strings.Split(strings.TrimSpace(original), "\n") {
		_, name, _ := strings.Cut(line, "  ")
		write(filepath.Join(stage, name), []byte(name))
		hashes += fmt.Sprintf("%x  %s\n", sha256.Sum256([]byte(name)), name)
	}
	if err := os.Chmod(stage, 0755); err != nil {
		t.Fatal(err)
	}
	if install(base, "check", dummyDeps) == nil {
		t.Fatal("accepted public stage")
	}
	if err := os.Chmod(stage, 0700); err != nil {
		t.Fatal(err)
	}
	auth := filepath.Join(base, ".town-authority.json")
	if err := os.Chmod(auth, 0644); err != nil {
		t.Fatal(err)
	}
	if install(base, "check", dummyDeps) == nil {
		t.Fatal("accepted shared authority")
	}
	if err := os.Chmod(auth, 0600); err != nil {
		t.Fatal(err)
	}
	if err := install(base, "check", dummyDeps); err != nil {
		t.Fatal(err)
	}
	write(filepath.Join(stage, relay), []byte("substitute"))
	if install(base, "install", dummyDeps) == nil {
		t.Fatal("unexpected relay accepted")
	}
	write(filepath.Join(stage, relay), []byte(relay))
	target := "agent-town/guest_launcher.py"
	src := filepath.Join(stage, target)
	write(src, []byte("broken"))
	if install(base, "install", dummyDeps) == nil {
		t.Fatal("accepted drift")
	}
	if _, err := os.Stat(filepath.Join(base, "agent-tools")); !os.IsNotExist(err) {
		t.Fatal("early publish")
	}
	if err := os.Remove(src); err != nil {
		t.Fatal(err)
	}
	if err := os.Symlink("bridge.py", src); err != nil {
		t.Fatal(err)
	}
	if install(base, "install", dummyDeps) == nil {
		t.Fatal("accepted link")
	}
	if err := os.Remove(src); err != nil {
		t.Fatal(err)
	}
	write(src, []byte(target))
	if err := install(base, "install", func(string, bool) error {
		revoked := g
		revoked.State = "paused"
		raw, err := json.Marshal(revoked)
		if err != nil {
			t.Fatal(err)
		}
		write(auth, raw)
		return nil
	}); err == nil {
		t.Fatal("published after authority was withdrawn")
	}
	write(auth, a)
	if err := install(base, "install", dummyDeps); err != nil {
		t.Fatal(err)
	}
	if install(base, "install", dummyDeps) == nil {
		t.Fatal("replaced installed guest")
	}
	if err := trusted(filepath.Join(base, target), false); err != nil {
		t.Fatal(err)
	}
	verify := func(want bool) {
		t.Helper()
		err := install(base, "verify", func(string, bool) error { t.Fatal("verify ran package manager"); return nil })
		if (err == nil) != want {
			t.Fatalf("verify want %v, got %v", want, err)
		}
	}
	verify(true)
	verify(true)
	extra := filepath.Join(base, "agent-town", "unexpected.py")
	write(extra, []byte("extra"))
	verify(false)
	if err := os.Remove(extra); err != nil {
		t.Fatal(err)
	}
	installed := filepath.Join(base, target)
	if err := os.Chmod(installed, 0644); err != nil {
		t.Fatal(err)
	}
	verify(false)
	if err := os.Chmod(installed, 0755); err != nil {
		t.Fatal(err)
	}
	verify(true)
	write(installed, []byte("changed"))
	verify(false)
	if err := os.Remove(installed); err != nil {
		t.Fatal(err)
	}
	verify(false)
	if err := os.Symlink(src, installed); err != nil {
		t.Fatal(err)
	}
	verify(false)

}

func dummyDeps(string, bool) error { return nil }

func TestOffLineChecksums(t *testing.T) {
	base := t.TempDir()
	dir := filepath.Join(base, "debs")
	if err := os.Mkdir(dir, 0700); err != nil {
		t.Fatal(err)
	}
	path := filepath.Join(dir, "python3_3.10.6-1~22.04_amd64.deb")
	payload := []byte("package")
	sums := []byte(fmt.Sprintf("%x  %s\n", sha256.Sum256(payload), filepath.Base(path)))
	for name, data := range map[string][]byte{path: payload, filepath.Join(dir, "SHA256SUMS"): sums} {
		if err := os.WriteFile(name, data, 0600); err != nil {
			t.Fatal(err)
		}
	}
	digest := fmt.Sprintf("%x", sha256.Sum256(sums))
	if _, err := verifiedDebs(base, digest); err != nil {
		t.Fatal(err)
	}
	if _, err := verifiedDebs(base, ""); err == nil {
		t.Fatal("accepted unpinned packages")
	}
	if err := os.WriteFile(path, []byte("modified"), 0600); err != nil {
		t.Fatal(err)
	}
	if _, err := verifiedDebs(base, digest); err == nil {
		t.Fatal("accepted substituted dependencies")
	}
}

func TestLocalPackageAcquisition(t *testing.T) {
	args := strings.Join(offlineArgs([]string{"/opt/.town-incoming/debs/fixture.deb"}), " ")
	if !strings.Contains(args, "Dir::Etc::sourcelist=/dev/null") || !strings.Contains(args, "Dir::Etc::sourceparts=-") || !strings.Contains(args, "--no-remove") || strings.Contains(args, "--no-download") {
		t.Fatal("repository or local acquisition policy drift")
	}
	if (stageError{"apt-install", 100}).Error() != "stage=apt-install exit=100" {
		t.Fatal("unexpected receipt")
	}
}

func TestDefaultCAOnlyWhenAbsent(t *testing.T) {
	d := t.TempDir()
	path := filepath.Join(d, "cert.pem")
	if err := linkDefaultCA(path); err != nil {
		t.Fatal(err)
	}
	if got, err := os.Readlink(path); err != nil || got != "/etc/ssl/certs/ca-certificates.crt" {
		t.Fatal(got, err)
	}
	if err := os.Remove(path); err != nil {
		t.Fatal(err)
	}
	if err := os.Symlink("custom-bundle", path); err != nil {
		t.Fatal(err)
	}
	if err := linkDefaultCA(path); err != nil {
		t.Fatal(err)
	}
	if got, err := os.Readlink(path); err != nil || got != "custom-bundle" {
		t.Fatal("custom trust replaced")
	}
}

func TestTenantOnlyReplacement(t *testing.T) {
	g, r := fixture()
	g.AgentRef = "centurion-eclipse"
	r.AgentRef = g.AgentRef
	for _, c := range []struct{ grant, request, accept bool }{
		{false, false, false}, {false, true, false}, {true, false, false}, {true, true, true},
	} {
		g.TenantOnly, r.TenantOnly = c.grant, c.request
		if (validate(g, r, time.Now()) == nil) != c.accept {
			t.Fatal(c)
		}
	}
	g.Tenant = "admin"
	if validate(g, r, time.Now()) == nil {
		t.Fatal("admin accepted")
	}
	g.Tenant = "re8ch"
	for _, ref := range []string{"town-test-host", "centurion-eclipse-r1", "centurion-", "centurion-../"} {
		g.AgentRef, r.AgentRef = ref, ref
		if validate(g, r, time.Now()) == nil {
			t.Fatal(ref)
		}
	}
}
