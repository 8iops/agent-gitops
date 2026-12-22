import pytest
from pathlib import Path

from test_ssa_release_executor import executor, prepare, Runner, NOW
from test_ssa_release_executor import rendered
from unified_bundle import compile_bundle, digest
import select_accepted_releases as selector
from shared_runtime_policy import (
    FROZEN_RELEASE, require_write_allowed, require_payload_allowed,
    require_contract_write_allowed,
)

ROOT = Path(__file__).resolve().parents[1]


@pytest.mark.parametrize("action", ["reconcile", "force-reconcile", "rollback", "reset", "resume"])
def test_frozen_writer_rejects_before_cluster_or_accepted_state_access(tmp_path, action):
    contract = {"metadata": {"name": FROZEN_RELEASE}}
    commands = []
    client = executor.Executor(runner=lambda *args, **kwargs: commands.append(args))
    with pytest.raises(executor.Rejected, match="legacy shared tenant-api delivery is frozen"):
        client.reconcile(contract, {"action": action}, tmp_path / "absent.bundle", tmp_path / "state")
    assert commands == []
    assert not (tmp_path / "state").exists()


def test_frozen_accepted_release_is_skipped_without_reading_runtime_state(tmp_path):
    entry = {"release-id": FROZEN_RELEASE}
    calls = []
    selected, skipped, invalid = selector.select([entry], tmp_path, lambda *a, **k: calls.append(a))
    assert selected == [] and invalid == [] and calls == []
    assert skipped == [(FROZEN_RELEASE, "legacy-shared-runtime-frozen")]


def test_independent_delivery_still_executes(tmp_path):
    contract, operation, bundle = prepare(tmp_path)
    result = executor.Executor(runner=Runner(), now=lambda: NOW).reconcile(
        contract, operation, bundle, tmp_path / "state", False)
    assert result["outcome"] == "healthy"


def test_shared_transaction_rejects_legacy_script_before_it_runs(tmp_path):
    import shared_writer
    contract = tmp_path / "contract.yaml"
    contract.write_text(f"metadata:\n  name: {FROZEN_RELEASE}\n")
    marker = tmp_path / "executed"
    script = tmp_path / "transaction.sh"
    script.write_text(f'touch "{marker}"\n')
    with pytest.raises(ValueError, match="legacy shared tenant-api delivery is frozen"):
        shared_writer.run(script, contract=contract)
    assert not marker.exists()


@pytest.mark.parametrize("kind,spec", [
    ("Deployment", {"template": {"spec": {"containers": [{"image": "registry.example/re8ch-tenant-mcp@sha256:" + "a" * 64}]}}}),
    ("CronJob", {"jobTemplate": {"spec": {"template": {"spec": {"initContainers": [{"image": "registry.example:5000/team/service-backend-tenant-mcp:v1"}]}}}}}),
    ("Pod", {"ephemeralContainers": [{"image": "re8ch-tenant-mcp:latest"}]}),
    ("MCPServer", {"image": "registry.example/re8ch-tenant-mcp:v1"}),
])
def test_shared_binary_cannot_be_published_under_another_workload_name(kind, spec):
    with pytest.raises(ValueError, match="legacy shared tenant-api delivery is frozen"):
        require_payload_allowed([{"apiVersion": "apps/v1", "kind": kind,
                                  "metadata": {"name": "new-name", "namespace": "demo"}, "spec": spec}])


def test_exact_tenant_api_identity_stays_frozen_after_image_or_release_rename():
    with pytest.raises(ValueError, match="legacy shared tenant-api delivery is frozen"):
        require_payload_allowed([{"apiVersion": "apps/v1", "kind": "Deployment",
                                  "metadata": {"name": "tenant-api", "namespace": "tenant-infrastructure"}}])


def test_config_text_is_not_a_runtime_image_and_independent_provider_stays_deliverable():
    require_payload_allowed([{"apiVersion": "v1", "kind": "ConfigMap", "metadata": {"name": "migration-note"},
                              "data": {"image": "registry.example/re8ch-tenant-mcp:old"}}])
    require_contract_write_allowed(ROOT / "contracts/agent-runtime-domain-tenant-infrastructure.yaml")


def frozen_bundle(tmp_path):
    contract, operation, bundle = prepare(tmp_path)
    raw = rendered().replace(b"registry.example/demo@", b"registry.example/re8ch-tenant-mcp@")
    archive, _ = compile_bundle(contract, raw)
    bundle.write_bytes(archive)
    operation["bundle"].update(digest=digest(archive), payloadDigest=digest(archive))
    return contract, operation, bundle


@pytest.mark.parametrize("action", ["reconcile", "force-reconcile"])
def test_actual_renamed_bundle_is_rejected_before_any_cluster_or_accepted_write(tmp_path, action):
    contract, operation, bundle = frozen_bundle(tmp_path)
    operation["action"] = action
    commands = []
    client = executor.Executor(runner=lambda *a, **k: commands.append(a), now=lambda: NOW)
    with pytest.raises(executor.Rejected, match="legacy shared tenant-api delivery is frozen"):
        client.reconcile(contract, operation, bundle, tmp_path / "state", False)
    assert commands == []
    assert list((tmp_path / "state").rglob("*.json")) == []


def test_automatic_rollback_rejects_cached_shared_binary_before_decryption_or_apply(tmp_path):
    contract, operation, bundle = frozen_bundle(tmp_path)
    store = executor.Store(tmp_path / "state", operation["releaseId"])
    store.cache_bundle(bundle, operation["bundle"]["digest"])
    commands = []
    client = executor.Executor(runner=lambda *a, **k: commands.append(a), now=lambda: NOW)
    with pytest.raises(executor.Rejected, match="legacy shared tenant-api delivery is frozen"):
        client.rollback({"appliedDigest": operation["bundle"]["digest"]}, {}, [], contract,
                        operation, "test-manager", store, "failed health")
    assert commands == []


def test_renamed_catalog_candidate_is_skipped_before_cluster_state_read(tmp_path):
    entry = {"release-id": "agent-runtime-exact-catalog-runtime-manager", "namespace": "tenant-infrastructure",
             "contract": "contracts/agent-runtime-exact-catalog-runtime-manager.yaml"}
    import shutil
    import yaml
    contract = tmp_path / entry["contract"]
    contract.parent.mkdir()
    shutil.copy(ROOT / entry["contract"], contract)
    source = yaml.safe_load(contract.read_text())["spec"]["source"]["path"]
    shutil.copytree(ROOT / source, tmp_path / source)
    manifest = tmp_path / source / "resources.yaml"
    docs = list(yaml.safe_load_all(manifest.read_text()))
    deployment = next(obj for obj in docs if obj and obj["kind"] == "Deployment")
    deployment["spec"]["template"]["spec"]["containers"][0]["image"] = "registry.example/re8ch-tenant-mcp:old"
    manifest.write_text(yaml.safe_dump_all(docs))
    calls = []
    selected, skipped, invalid = selector.select([entry], tmp_path, lambda *a, **k: calls.append(a))
    assert selected == [] and invalid == [] and calls == []
    assert skipped == [(entry["release-id"], "legacy-shared-runtime-frozen")]


def test_removing_exact_reservation_does_not_restore_shared_deployment_to_domain():
    from compile_domain import classify
    item = {"apiVersion": "apps/v1", "kind": "Deployment",
            "metadata": {"name": "tenant-api", "namespace": "tenant-infrastructure"}}
    assert classify(item, set()) == "legacy-shared-runtime-frozen"


@pytest.mark.parametrize("version,kind,name", [
    ("apps/v1", "Deployment", "tenant-api"),
    ("v1", "PersistentVolumeClaim", "tenant-platform-state"),
    ("networking.k8s.io/v1", "NetworkPolicy", "tenant-api"),
])
def test_retired_objects_stay_out_of_domain_and_replay(version, kind, name):
    from compile_domain import classify
    obj = {"apiVersion": version, "kind": kind,
           "metadata": {"namespace": "tenant-infrastructure", "name": name}}
    assert classify(obj, set()) == "legacy-shared-runtime-frozen"
    with pytest.raises(ValueError, match="legacy shared tenant-api delivery is frozen"):
        require_payload_allowed([obj])
