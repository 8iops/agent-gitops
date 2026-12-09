from pathlib import Path

import yaml


ROOT = Path(__file__).resolve().parents[1]
SETUP_ACTION = ROOT / ".github/actions/setup-gitops-cli/action.yml"
WORKFLOWS = [
    ROOT / ".github/workflows/static-release.yml",
    ROOT / ".github/workflows/agent-runtime-reconcile.yml",
]


def test_release_workflows_use_repository_gitops_transport_only():
    text = "\n".join(path.read_text() for path in WORKFLOWS)

    assert "fluxcd/flux2/action" not in text
    assert "flux push artifact" not in text
    assert "flux pull artifact" not in text
    assert text.count("uses: ./.github/actions/setup-gitops-cli") == 4
    assert text.count("gitops artifact push") == 1
    assert text.count("gitops artifact pull") == 3


def test_setup_installs_attested_commit_addressed_cli_without_building_go():
    text = SETUP_ACTION.read_text()

    assert "actions/setup-go" not in text
    assert "go build" not in text
    assert "operations/gitops-cli-install.sh" in text
    assert "GITOPS_CLI_VERSION: 7b6044bf9a9e62dd814bba9bf23208a287bac5ae" in text
    assert "GITOPS_CLI_SHA256_AMD64: 2ee6272fb6703ab4530a8a7983410b3463b7e7b401b009eb1b98012540dcdaca" in text
    assert "GITOPS_CLI_SHA256_ARM64: d769d67e419bdc293818426a5b240ff6320120c82d5d8c07dfccf4d2e5f857ce" in text


def test_publish_preserves_reproducible_metadata_and_machine_evidence():
    workflow = yaml.safe_load((ROOT / ".github/workflows/static-release.yml").read_text())
    publish = next(step for step in workflow["jobs"]["compile-sign"]["steps"] if step.get("id") == "publish")
    script = publish["run"]

    assert "gitops artifact push" in script
    assert "--reproducible" in script
    assert '--source "https://github.com/${GITHUB_REPOSITORY}"' in script
    assert '--revision "main@sha1:${GITHUB_SHA}"' in script
    assert "delivery.re8ch.com/release-id=" in script
    assert "delivery.re8ch.com/mode=shadow" in script
    assert 'json.load(open(sys.argv[1]))["digest"]' in script


def test_executor_rollback_uses_immutable_gitops_pull():
    text = (ROOT / "operations/releases/ssa_executor.py").read_text()

    assert '"gitops", "artifact", "pull"' in text
    assert 'previous["bundleReference"] + "@" + rollback_digest' in text
    assert '"flux", "pull", "artifact"' not in text
