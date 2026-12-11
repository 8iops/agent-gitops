import pytest

from test_ssa_release_executor import executor, prepare, Runner, NOW
import select_accepted_releases as selector
from shared_runtime_policy import FROZEN_RELEASE, require_write_allowed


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
    require_write_allowed("agent-runtime-exact-catalog-runtime-manager")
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
