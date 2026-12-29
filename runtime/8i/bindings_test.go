//go:build providerqa

package eighti

import (
	"encoding/json"
	"os"
	"path/filepath"
	"testing"
)

func TestPrivateCustodyRejectsUnsafeProjection(t *testing.T) {
	path := filepath.Join(t.TempDir(), "credential")
	raw, _ := json.Marshal(CredentialProjection{CredentialRef: "opaque"})
	if e := os.WriteFile(path, raw, 0600); e != nil {
		t.Fatal(e)
	}
	if _, e := privateProjection(path); e != nil {
		t.Fatal(e)
	}
	link := path + "-link"
	if e := os.Symlink(path, link); e != nil {
		t.Fatal(e)
	}
	if _, e := privateProjection(link); e == nil {
		t.Fatal("symlink accepted")
	}
	os.Chmod(path, 0644)
	if _, e := privateProjection(path); e == nil {
		t.Fatal("public custody accepted")
	}
	os.Chmod(path, 0600)
	os.WriteFile(path, append(raw, []byte(" {}")...), 0600)
	if _, e := privateProjection(path); e == nil {
		t.Fatal("multiple JSON accepted")
	}
	os.WriteFile(path, make([]byte, 16385), 0600)
	if _, e := privateProjection(path); e == nil {
		t.Fatal("oversize accepted")
	}
}
