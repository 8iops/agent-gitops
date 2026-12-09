package eighti

import (
	"os"
	"path/filepath"
	"strings"
	"syscall"
	"testing"
)

func TestPrivateUpstreamTokenRejectsUnsafeCustody(t *testing.T) {
	dir := t.TempDir()
	path := filepath.Join(dir, "token")
	if e := os.WriteFile(path, []byte("fixture-token"), 0600); e != nil {
		t.Fatal(e)
	}
	if _, e := privateUpstreamToken(path); e != nil {
		t.Fatal(e)
	}
	link := filepath.Join(dir, "link")
	if e := os.Symlink(path, link); e != nil {
		t.Fatal(e)
	}
	if _, e := privateUpstreamToken(link); e == nil {
		t.Fatal("symlink accepted")
	}
	os.Chmod(path, 0644)
	if _, e := privateUpstreamToken(path); e == nil {
		t.Fatal("world-readable token accepted")
	}
	os.Chmod(path, 0600)
	os.WriteFile(path, []byte(strings.Repeat("x", 16385)), 0600)
	if _, e := privateUpstreamToken(path); e == nil {
		t.Fatal("oversized custody accepted")
	}
	fifo := filepath.Join(dir, "fifo")
	if e := syscall.Mkfifo(fifo, 0600); e != nil {
		t.Fatal(e)
	}
	if _, e := privateUpstreamToken(fifo); e == nil {
		t.Fatal("FIFO accepted")
	}
}
func TestOpenedUpstreamTokenCannotFollowPathReplacement(t *testing.T) {
	dir := t.TempDir()
	path := filepath.Join(dir, "token")
	os.WriteFile(path, []byte("original-fixture-token"), 0600)
	file, e := openPrivateUpstreamToken(path)
	if e != nil {
		t.Fatal(e)
	}
	defer file.Close()
	os.Rename(path, filepath.Join(dir, "old"))
	os.WriteFile(path, []byte("replacement-must-not-be-read"), 0644)
	value, e := readOpenedUpstreamToken(file)
	if e != nil || value != "original-fixture-token" {
		t.Fatal("opened identity was replaced", e)
	}
	if _, e := privateUpstreamToken(path); e == nil {
		t.Fatal("unsafe replacement accepted on next open")
	}
}
