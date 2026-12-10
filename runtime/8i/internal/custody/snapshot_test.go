package custody

import (
	"os"
	"path/filepath"
	"strings"
	"syscall"
	"testing"
)

func projection(t *testing.T) (string, string) {
	t.Helper()
	src := t.TempDir()
	dst := t.TempDir()
	if e := os.Mkdir(filepath.Join(src, "generation"), 0700); e != nil {
		t.Fatal(e)
	}
	if e := os.Symlink("generation", filepath.Join(src, "..data")); e != nil {
		t.Fatal(e)
	}
	return src, dst
}
func TestSnapshotPrivateAndRestartRefresh(t *testing.T) {
	src, dst := projection(t)
	input := filepath.Join(src, "generation", "alice.json")
	os.WriteFile(input, []byte(`{"canary":"first"}`), 0440)
	for _, value := range []string{"first", "second"} {
		os.Chmod(input, 0600)
		os.WriteFile(input, []byte(value), 0440)
		n, e := Prepare(src, dst, []string{"alice.json"})
		if e != nil || n != 1 {
			t.Fatalf("snapshot failed: %v", e)
		}
		info, e := os.Lstat(filepath.Join(dst, "alice.json"))
		if e != nil || !info.Mode().IsRegular() || info.Mode().Perm() != 0600 || int(info.Sys().(*syscall.Stat_t).Uid) != os.Geteuid() {
			t.Fatal("output custody boundary")
		}
		data, _ := os.ReadFile(filepath.Join(dst, "alice.json"))
		if string(data) != value {
			t.Fatal("restart snapshot stale")
		}
	}
}
func TestProjectionAndInputEscapesFailClosed(t *testing.T) {
	for _, mode := range []string{"projection-escape", "file-escape", "pipe", "oversize", "empty", "duplicate", "path", "output-link"} {
		t.Run(mode, func(t *testing.T) {
			src, dst := projection(t)
			outside := t.TempDir()
			os.WriteFile(filepath.Join(outside, "outside"), []byte("private"), 0600)
			name := "alice.json"
			input := filepath.Join(src, "generation", name)
			os.WriteFile(input, []byte("valid"), 0440)
			keys := []string{name}
			switch mode {
			case "projection-escape":
				os.Remove(filepath.Join(src, "..data"))
				os.Symlink(outside, filepath.Join(src, "..data"))
			case "file-escape":
				os.Remove(input)
				os.Symlink(filepath.Join(outside, "outside"), input)
			case "pipe":
				os.Remove(input)
				if e := syscall.Mkfifo(input, 0600); e != nil {
					t.Fatal(e)
				}
			case "oversize":
				os.Chmod(input, 0600)
				os.WriteFile(input, []byte(strings.Repeat("x", MaxFileBytes+1)), 0440)
			case "empty":
				os.Chmod(input, 0600)
				os.WriteFile(input, nil, 0440)
			case "duplicate":
				keys = append(keys, name)
			case "path":
				keys = []string{"../outside"}
			case "output-link":
				os.Symlink(filepath.Join(outside, "outside"), filepath.Join(dst, name))
			}
			if _, e := Prepare(src, dst, keys); e == nil {
				t.Fatal("unsafe snapshot accepted")
			}
			raw, _ := os.ReadFile(filepath.Join(outside, "outside"))
			if string(raw) != "private" {
				t.Fatal("external file modified")
			}
		})
	}
}
func TestPinnedGenerationDoesNotMixCredentials(t *testing.T) {
	src, dst := projection(t)
	os.Mkdir(filepath.Join(src, "other"), 0700)
	keys := []string{"a", "b"}
	for _, g := range []string{"generation", "other"} {
		for _, k := range keys {
			os.WriteFile(filepath.Join(src, g, k), []byte(g), 0440)
		}
	}
	stop := make(chan struct{})
	done := make(chan struct{})
	go func() {
		defer close(done)
		for {
			select {
			case <-stop:
				return
			default:
			}
			for _, g := range []string{"generation", "other"} {
				tmp := filepath.Join(src, "next")
				os.Remove(tmp)
				os.Symlink(g, tmp)
				os.Rename(tmp, filepath.Join(src, "..data"))
			}
		}
	}()
	defer func() { close(stop); <-done }()
	for i := 0; i < 12; i++ {
		if _, e := Prepare(src, dst, keys); e != nil {
			t.Fatal(e)
		}
		a, _ := os.ReadFile(filepath.Join(dst, "a"))
		b, _ := os.ReadFile(filepath.Join(dst, "b"))
		if string(a) != string(b) {
			t.Fatal("mixed projected generations")
		}
	}
}
