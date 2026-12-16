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

// Jammy needs its local file acquisition method for explicitly supplied .deb
// paths. Disable all configured package sources instead of blocking that method.
func offlineArgs(packages []string) []string {
	return append([]string{"-o", "Dir::Etc::sourcelist=/dev/null", "-o", "Dir::Etc::sourceparts=-", "-o", "Dir::Cache::pkgcache=", "-o", "Dir::Cache::srcpkgcache=", "--no-remove", "--no-install-recommends", "-y", "install"}, packages...)
}

type stageError struct {
	stage string
	code  int
}

func (s stageError) Error() string { return fmt.Sprintf("stage=%s exit=%d", s.stage, s.code) }

// Jammy's OpenSSL default CA file may be absent even after the Debian
// CA bundle was generated. Never replace an existing trust configuration.
func linkDefaultCA(path string) error {
	if _, err := os.Lstat(path); err == nil {
		return nil
	} else if !os.IsNotExist(err) {
		return err
	}
	return os.Symlink("/etc/ssl/certs/ca-certificates.crt", path)
}

func dependencies(stage string, apply bool) error {
	osRelease, err := os.ReadFile("/etc/os-release")
	if err != nil || !bytes.Contains(osRelease, []byte("\nID=ubuntu\n")) || !bytes.Contains(osRelease, []byte("\nVERSION_CODENAME=jammy\n")) {
		return stageError{"os-release", -1}
	}
	packages, err := verifiedDebs(stage, packageDigest)
	if err != nil {
		return stageError{"package-digest", -1}
	}
	run := func(stage, path string, args ...string) error {
		c := exec.Command(path, args...)
		c.Dir = "/"
		c.Env = []string{"PATH=/usr/sbin:/usr/bin:/sbin:/bin", "DEBIAN_FRONTEND=noninteractive", "LC_ALL=C"}
		if err := c.Run(); err != nil {
			if e, ok := err.(*exec.ExitError); ok {
				return stageError{stage, e.ExitCode()}
			}
			return stageError{stage, -1}
		}
		return nil
	}
	args := offlineArgs(packages)
	if err = run("apt-simulation", "/usr/bin/apt-get", append([]string{"--simulate"}, args...)...); err != nil || !apply {
		return err
	}
	if err = run("apt-install", "/usr/bin/apt-get", args...); err != nil {
		return err
	}
	if err = run("python-import", "/usr/bin/python3", "-I", "-c", "import ssl, socket, fcntl, http.server"); err != nil {
		return err
	}
	// A download-only package image may have no generated trust bundle. Preserve
	// any operator-provided roots and verify both the bundle and default context.
	if err = run("ca-refresh", "/usr/sbin/update-ca-certificates"); err != nil {
		return err
	}
	if err = run("ca-bundle", "/usr/bin/python3", "-I", "-c", "import ssl; assert ssl.create_default_context(cafile='/etc/ssl/certs/ca-certificates.crt').get_ca_certs()"); err != nil {
		return err
	}
	if err = linkDefaultCA("/usr/lib/ssl/cert.pem"); err != nil {
		return stageError{"ca-default-link", -1}
	}
	if err = run("ca-default", "/usr/bin/python3", "-I", "-c", "import ssl; assert ssl.create_default_context().get_ca_certs()"); err != nil {
		return err
	}
	if err = run("git", "/usr/bin/git", "--version"); err != nil {
		return err
	}
	return run("unshare", "/usr/bin/unshare", "--version")
}
