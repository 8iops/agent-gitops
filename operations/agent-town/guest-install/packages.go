package main

import (
	"bytes"
	"crypto/sha256"
	"fmt"
	"io"
	"os"
	"os/exec"
	"path/filepath"
	"regexp"
	"strings"
)

// Injected by the signed build from the digest-pinned runtime image.
var packageDigest string

func verifiedDebs(stage, digest string) ([]string, error) {
	dir := filepath.Join(stage, "debs")
	manifest := filepath.Join(dir, "SHA256SUMS")
	if trusted(dir, true) != nil || trusted(manifest, false) != nil {
		return nil, rejected
	}
	raw, err := os.ReadFile(manifest)
	if err != nil || digest != fmt.Sprintf("%x", sha256.Sum256(raw)) {
		return nil, rejected
	}
	filename := regexp.MustCompile(`^[a-z0-9+.\-]+_[A-Za-z0-9+.~%:\-]+_(amd64|all)\.deb$`)
	var packages []string
	for _, line := range strings.Split(strings.TrimSpace(string(raw)), "\n") {
		h, name, ok := strings.Cut(line, "  ")
		if !ok || !filename.MatchString(name) {
			return nil, rejected
		}
		path := filepath.Join(dir, name)
		if err = copyChecked(path, h, io.Discard); err != nil {
			return nil, err
		}
		packages = append(packages, path)
	}
	return packages, nil
}

func dependencies(stage string, apply bool) error {
	osRelease, err := os.ReadFile("/etc/os-release")
	if err != nil || !bytes.Contains(osRelease, []byte("\nID=ubuntu\n")) || !bytes.Contains(osRelease, []byte("\nVERSION_CODENAME=jammy\n")) {
		return rejected
	}
	packages, err := verifiedDebs(stage, packageDigest)
	if err != nil {
		return err
	}
	run := func(path string, args ...string) error {
		c := exec.Command(path, args...)
		c.Dir = "/"
		c.Env = []string{"PATH=/usr/sbin:/usr/bin:/sbin:/bin", "DEBIAN_FRONTEND=noninteractive", "LC_ALL=C"}
		return c.Run()
	}
	args := []string{"--no-download", "--no-remove", "--no-install-recommends", "-y", "install"}
	args = append(args, packages...)
	if err = run("/usr/bin/apt-get", append([]string{"--simulate"}, args...)...); err != nil || !apply {
		return err
	}
	if err = run("/usr/bin/apt-get", args...); err != nil {
		return err
	}
	if err = run("/usr/bin/python3", "-I", "-c", "import ssl, socket, fcntl, http.server; assert ssl.create_default_context().get_ca_certs()"); err != nil {
		return err
	}
	if err = run("/usr/bin/git", "--version"); err != nil {
		return err
	}
	return run("/usr/bin/unshare", "--version")
}
