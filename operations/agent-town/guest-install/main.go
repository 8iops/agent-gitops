// Initial software placement only. Never creates sessions or operates a sandbox lifecycle.
package main

import (
	"crypto/sha256"
	_ "embed"
	"encoding/json"
	"errors"
	"fmt"
	"io"
	"os"
	"path/filepath"
	"regexp"
	"runtime"
	"strings"
	"syscall"
	"time"
)

//go:embed SHA256SUMS
var hashes string

// The same build that signs the installer compiles the independent relay.
var relayDigest string
var rejected = errors.New("guest preflight rejected")
var uuid = regexp.MustCompile("^[0-9a-f]{8}(-[0-9a-f]{4}){3}-[0-9a-f]{12}$")
var role = regexp.MustCompile("^town-test-(courier|host|scout)$")

var centurion = regexp.MustCompile("^centurion-[a-z]+$")

type identity struct {
	TenantOnly bool `json:"tenantOnly,omitempty"`
	AgentRef   string
	RuntimeUID string
	UserID     string
	SandboxID  string
}
type grant struct {
	identity
	Tenant, State, NetworkClass, Model string
	Cutoff                             time.Time
}
type request struct {
	identity
	Model  string
	Cutoff time.Time
}

func validate(g grant, r request, now time.Time) error {
	allowed := role.MatchString(g.AgentRef) && !g.TenantOnly || centurion.MatchString(g.AgentRef) && g.TenantOnly
	if g.identity != r.identity || !allowed || !uuid.MatchString(g.UserID) || !uuid.MatchString(g.RuntimeUID) || !regexp.MustCompile("^[0-9a-f]{32}$").MatchString(g.SandboxID) ||
		g.Tenant != "re8ch" || g.State != "running" || g.NetworkClass != "restricted" ||
		g.Model != r.Model || (r.Model != "gpt-5.6-sol" && r.Model != "gpt-6.1-sol") ||
		!r.Cutoff.After(now) || r.Cutoff.After(g.Cutoff) {
		return rejected
	}
	return nil
}

// Every path component must be protected before the next one is accessed.
func trusted(path string, dir bool) error {
	info, err := os.Lstat(path)
	if err != nil {
		return err
	}
	st := info.Sys().(*syscall.Stat_t)
	if st.Uid != uint32(os.Geteuid()) || info.Mode().Perm()&0022 != 0 || info.IsDir() != dir || (!dir && (!info.Mode().IsRegular() || st.Nlink != 1)) {
		return rejected
	}
	return nil
}

func read(path string, out any) error {
	if err := trusted(path, false); err != nil {
		return err
	}
	info, err := os.Lstat(path)
	if err != nil || info.Mode().Perm() != 0600 || info.Size() > 4096 {
		return rejected
	}
	b, err := os.ReadFile(path)
	if err != nil || len(b) > 4096 {
		return rejected
	}
	d := json.NewDecoder(strings.NewReader(string(b)))
	d.DisallowUnknownFields()
	if d.Decode(out) != nil || d.Decode(new(any)) != io.EOF {
		return rejected
	}
	return nil
}

func copyChecked(src, hash string, out io.Writer) error {
	if err := trusted(src, false); err != nil {
		return err
	}
	f, err := os.Open(src)
	if err != nil {
		return err
	}
	defer f.Close()
	if info, err := f.Stat(); err != nil || info.Size() > 320<<20 {
		return rejected
	}
	sum := sha256.New()
	if _, err := io.Copy(io.MultiWriter(out, sum), io.LimitReader(f, 320<<20)); err != nil {
		return err
	}
	if fmt.Sprintf("%x", sum.Sum(nil)) != hash {
		return rejected
	}
	return nil
}

func install(base string, mode string, deps func(string, bool) error) error {
	apply := mode == "install"
	if !apply && mode != "check" && mode != "verify" {
		return rejected
	}
	stage := filepath.Join(base, ".town-incoming")
	for _, d := range []string{base, stage} {
		if err := trusted(d, true); err != nil {
			return err
		}
	}
	lock, err := os.Open(stage)
	if err != nil {
		return err
	}
	defer lock.Close()
	info, err := lock.Stat()
	if err != nil || info.Mode().Perm() != 0700 {
		return rejected
	}
	if err = syscall.Flock(int(lock.Fd()), syscall.LOCK_EX|syscall.LOCK_NB); err != nil {
		return err
	}
	var g grant
	var r request
	if read(filepath.Join(base, ".town-authority.json"), &g) != nil || read(filepath.Join(stage, "request.json"), &r) != nil || validate(g, r, time.Now()) != nil {
		return rejected
	}
	dirs := []string{"codex-cli-0.174.0", "agent-tools", "agent-town"}
	if mode != "verify" {
		for _, d := range dirs {
			if _, err := os.Lstat(filepath.Join(base, d)); !os.IsNotExist(err) {
				return errors.New("existing runtime requires separate upgrade")
			}
		}
	}
	tmp := ""
	if apply {
		tmp, err = os.MkdirTemp(base, ".town-stage-")
		if err != nil {
			return err
		}
		defer os.RemoveAll(tmp)
	}
	if !regexp.MustCompile("^[a-f0-9]{64}$").MatchString(relayDigest) {
		return rejected
	}
	manifest := strings.TrimSpace(hashes) + "\n" + relayDigest + "  agent-tools/github-socket"
	expected := map[string]string{}
	for _, line := range strings.Split(manifest, "\n") {
		h, name, ok := strings.Cut(line, "  ")
		if !ok || !filepath.IsLocal(name) || filepath.Clean(name) != name {
			return rejected
		}
		if mode == "verify" {
			expected[filepath.Join(base, name)] = h
			for dir := filepath.Dir(name); dir != "."; dir = filepath.Dir(dir) {
				expected[filepath.Join(base, dir)] = ""
			}
			continue
		}
		src := filepath.Join(stage, name)
		dir := ""
		for _, part := range strings.Split(filepath.Dir(name), "/") {
			dir = filepath.Join(dir, part)
			// Files are at most two directories below the protected stage.
			if err = trusted(filepath.Join(stage, dir), true); err != nil {
				return err
			}
		}
		if !apply {
			if err = copyChecked(src, h, io.Discard); err != nil {
				return err
			}
			continue
		}
		dest := filepath.Join(tmp, name)
		if err = os.MkdirAll(filepath.Dir(dest), 0755); err != nil {
			return err
		}
		for dir := filepath.Dir(dest); dir != tmp; dir = filepath.Dir(dir) {
			if err = os.Chmod(dir, 0755); err != nil {
				return err
			}
		}
		f, e := os.OpenFile(dest, os.O_CREATE|os.O_EXCL|os.O_WRONLY, 0755)
		if e != nil {
			return e
		}
		e = copyChecked(src, h, f)
		if e == nil {
			e = f.Chmod(0755)
		}
		if e == nil {
			e = f.Sync()
		}
		closeErr := f.Close()
		if e != nil || closeErr != nil {
			return rejected
		}
	}
	if validate(g, r, time.Now()) != nil {
		return rejected
	}
	if mode == "verify" {
		// A lost receipt must never cause a package transaction to be replayed.
		for _, dir := range dirs {
			err := filepath.WalkDir(filepath.Join(base, dir), func(path string, entry os.DirEntry, err error) error {
				hash, known := expected[path]
				if err != nil || !known || trusted(path, hash == "") != nil {
					return rejected
				}
				info, err := entry.Info()
				if err != nil || info.Mode()&(os.ModePerm|os.ModeSetuid|os.ModeSetgid|os.ModeSticky) != 0755 {
					return rejected
				}
				delete(expected, path)
				if hash != "" {
					return copyChecked(path, hash, io.Discard)
				}
				return nil
			})
			if err != nil {
				return err
			}
		}
		if len(expected) != 0 {
			return rejected
		}
	} else if err := deps(stage, apply); err != nil {
		return err
	}
	if mode == "check" {
		return nil
	}
	var current grant
	if read(filepath.Join(base, ".town-authority.json"), &current) != nil || g != current || validate(current, r, time.Now()) != nil {
		return rejected
	}
	if mode == "verify" {
		return nil
	}
	// Publish launcher last. Never replace a configured guest.
	for i, d := range dirs {
		if err = os.Rename(filepath.Join(tmp, d), filepath.Join(base, d)); err != nil {
			for _, prior := range dirs[:i] {
				if os.Rename(filepath.Join(base, prior), filepath.Join(tmp, prior)) != nil {
					return errors.New("partial install requires inspection")
				}
			}
			return err
		}
	}
	return nil
}

func main() {
	if runtime.GOOS != "linux" || runtime.GOARCH != "amd64" || os.Geteuid() != 0 || len(os.Args) != 2 || (os.Args[1] != "check" && os.Args[1] != "install" && os.Args[1] != "verify") {
		os.Exit(2)
	}
	if err := install("/opt", os.Args[1], dependencies); err != nil {
		var stage stageError
		if errors.As(err, &stage) {
			fmt.Fprintln(os.Stderr, "guest installation rejected", stage)
		} else {
			fmt.Fprintln(os.Stderr, "guest installation rejected stage=authority-or-placement")
		}
		os.Exit(1)
	}
	fmt.Println("software-" + os.Args[1] + "-ok")
}
