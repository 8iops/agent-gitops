from pathlib import Path
import hashlib
import os
import platform
import subprocess

import pytest
import yaml


ROOT = Path(__file__).resolve().parents[1]


def test_release_builds_each_runner_architecture_once_and_attests_it():
    workflow = yaml.safe_load((ROOT / ".github/workflows/gitops-cli-release.yml").read_text())
    build = workflow["jobs"]["build"]
    assert build["strategy"]["matrix"]["arch"] == ["amd64", "arm64"]
    rendered = (ROOT / ".github/workflows/gitops-cli-release.yml").read_text()
    assert "CGO_ENABLED: \"0\"" in rendered
    assert "actions/attest-build-provenance@" in rendered
    assert 'TAG: gitops-cli-${{ github.sha }}' in rendered
    assert "diff -r dist remote" in rendered
    assert "--clobber" not in rendered


def test_installer_is_checksum_pinned_and_rejects_mutable_versions():
    script = (ROOT / "operations/gitops-cli-install.sh").read_text()
    assert "GITOPS_CLI_VERSION must be a full commit SHA" in script
    assert "GITOPS_CLI_SHA256_AMD64" in script
    assert "GITOPS_CLI_SHA256_ARM64" in script
    assert "sha256sum --check --status" in script
    assert "curl --fail" in script
    assert "releases/latest" not in script


@pytest.mark.skipif(platform.system() != "Linux", reason="production installer targets Linux runners")
def test_installer_accepts_only_the_pinned_binary(tmp_path):
    version = "a" * 40
    arch = "amd64" if platform.machine() in {"x86_64", "amd64"} else "arm64"
    asset = f"gitops-linux-{arch}"
    release = tmp_path / f"gitops-cli-{version}"
    release.mkdir()
    payload = b"pinned-gitops-client\n"
    (release / asset).write_bytes(payload)
    destination = tmp_path / "install"
    env = {
        **os.environ,
        "GITOPS_CLI_VERSION": version,
        "GITOPS_CLI_INSTALL_DIR": str(destination),
        "GITOPS_CLI_BASE_URL": tmp_path.as_uri(),
        f"GITOPS_CLI_SHA256_{arch.upper()}": hashlib.sha256(payload).hexdigest(),
    }
    subprocess.run([str(ROOT / "operations/gitops-cli-install.sh")], env=env, check=True)
    assert (destination / "gitops").read_bytes() == payload


@pytest.mark.skipif(platform.system() != "Linux", reason="production installer targets Linux runners")
@pytest.mark.parametrize("base_url, digest", [("file:///does-not-exist", "0" * 64), ("file:///tmp", "g" * 64)])
def test_installer_fails_closed_for_offline_or_invalid_inputs(tmp_path, base_url, digest):
    arch = "AMD64" if platform.machine() in {"x86_64", "amd64"} else "ARM64"
    env = {
        **os.environ,
        "GITOPS_CLI_VERSION": "b" * 40,
        "GITOPS_CLI_INSTALL_DIR": str(tmp_path / "install"),
        "GITOPS_CLI_BASE_URL": base_url,
        f"GITOPS_CLI_SHA256_{arch}": digest,
    }
    result = subprocess.run([str(ROOT / "operations/gitops-cli-install.sh")], env=env)
    assert result.returncode != 0
    assert not (tmp_path / "install/gitops").exists()
