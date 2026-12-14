// Package custody prepares one private startup snapshot from a customer Secret.
// The running server retains its stricter no-symlink credential reader.
package custody

import (
	"crypto/rand"
	"encoding/hex"
	"errors"
	"io"
	"os"
	"path/filepath"
	"regexp"
	"strings"
	"syscall"
)

const MaxFileBytes = 16384

var flatName = regexp.MustCompile(`^[a-zA-Z0-9][a-zA-Z0-9_.-]{0,62}$`)

// Prepare pins one Kubernetes projection generation, validates all inputs before
// writing, and atomically replaces each output. Call only before the app starts;
// this is a snapshot, not hot credential rotation or a multi-file live transaction.
func Prepare(source, destination string, names []string) (int, error) {
	if !filepath.IsAbs(source) || !filepath.IsAbs(destination) || len(names) == 0 || len(names) > 64 {
		return 0, errors.New("invalid custody snapshot binding")
	}
	seen := map[string]bool{}
	for _, n := range names {
		if !flatName.MatchString(n) || strings.Contains(n, "..") || seen[n] {
			return 0, errors.New("invalid or duplicate custody file key")
		}
		seen[n] = true
	}
	input, e := os.OpenRoot(source)
	if e != nil {
		return 0, errors.New("custody source unavailable")
	}
	defer input.Close()
	// OpenRoot cannot follow ..data outside the mounted source; its descriptor pins
	// the single projected generation even if kubelet changes the ..data symlink.
	generation, e := input.OpenRoot("..data")
	if e != nil {
		return 0, errors.New("custody Secret projection unavailable")
	}
	defer generation.Close()
	output, e := os.OpenRoot(destination)
	if e != nil {
		return 0, errors.New("custody destination unavailable")
	}
	defer output.Close()
	srcInfo, e := input.Stat(".")
	if e != nil {
		return 0, errors.New("custody source unavailable")
	}
	dstInfo, e := output.Stat(".")
	if e != nil || os.SameFile(srcInfo, dstInfo) {
		return 0, errors.New("custody roots must differ")
	}
	data := map[string][]byte{}
	for _, n := range names {
		f, err := generation.OpenFile(n, os.O_RDONLY|syscall.O_NONBLOCK, 0)
		if err != nil {
			return 0, errors.New("custody input unavailable")
		}
		info, err := f.Stat()
		if err != nil || !info.Mode().IsRegular() || info.Size() > MaxFileBytes {
			f.Close()
			return 0, errors.New("custody input is not a bounded regular file")
		}
		raw, err := io.ReadAll(io.LimitReader(f, MaxFileBytes+1))
		f.Close()
		if err != nil || len(raw) == 0 || len(raw) > MaxFileBytes {
			return 0, errors.New("custody input exceeds bounds")
		}
		if n == "agent-session-targets.json" && !validSessionTargets(raw) {
			return 0, errors.New("invalid agent session targets")
		}
		data[n] = raw
	}
	for _, n := range names {
		if old, err := output.Lstat(n); err == nil {
			stat, ok := old.Sys().(*syscall.Stat_t)
			if !old.Mode().IsRegular() || old.Mode().Perm() != 0600 || !ok || int(stat.Uid) != os.Geteuid() {
				return 0, errors.New("custody output is not an owned private file")
			}
		} else if !errors.Is(err, os.ErrNotExist) {
			return 0, errors.New("custody output unavailable")
		}
	}
	for _, n := range names {
		nonce := make([]byte, 16)
		if _, e = rand.Read(nonce); e != nil {
			return 0, errors.New("custody random source unavailable")
		}
		temp := ".snapshot-" + hex.EncodeToString(nonce)
		f, err := output.OpenFile(temp, os.O_WRONLY|os.O_CREATE|os.O_EXCL, 0600)
		if err != nil {
			return 0, errors.New("custody output creation failed")
		}
		_, err = f.Write(data[n])
		if err == nil {
			err = f.Sync()
		}
		info, statErr := f.Stat()
		closeErr := f.Close()
		stat, ok := infoSys(info)
		if err != nil || statErr != nil || closeErr != nil || !ok || int(stat.Uid) != os.Geteuid() || info.Mode().Perm() != 0600 {
			output.Remove(temp)
			return 0, errors.New("custody private output write failed")
		}
		if err = output.Rename(temp, n); err != nil {
			output.Remove(temp)
			return 0, errors.New("custody output publication failed")
		}
	}
	dir, e := output.Open(".")
	if e != nil {
		return 0, errors.New("custody directory unavailable")
	}
	defer dir.Close()
	if e = dir.Sync(); e != nil {
		return 0, errors.New("custody directory synchronization failed")
	}
	return len(names), nil
}
func infoSys(info os.FileInfo) (*syscall.Stat_t, bool) {
	if info == nil {
		return nil, false
	}
	s, ok := info.Sys().(*syscall.Stat_t)
	return s, ok
}
