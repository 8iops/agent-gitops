import importlib.util
import json
from pathlib import Path

path = Path(__file__).parents[1] / "runtime/agent-town/coordinator_memory.py"
spec = importlib.util.spec_from_file_location("memory", path)
m = importlib.util.module_from_spec(spec)
spec.loader.exec_module(m)


def scan(previous, revision="a", status="ok", visible=True):
    records = {"issues/7": dict(tags=["merged_pending_acceptance"], digest=revision,
        resources=["storage", "identity", "storage"], body="PRIVATE")}
    state = dict(observed_at=revision, inventory_ok=True, repos={"private":dict(
        id=12, route="product", line="software", status=status, archived=False,
        records=records if visible else {})})
    stats = m.update(previous, state)
    return state, stats


def test_idempotent_thread_and_independent_contracts():
    initial, _ = scan({})
    after, stats = scan(initial)
    assert stats["unchanged"] == 1
    key = "12/issues/7"
    case = after["coordination"]["threads"][key]
    assert len(case["history"]) == 1
    assert len(after["coordination"]["dependency_inbox"]["biziops"]) == 1
    assert set(case["dependencies"]) == {"strata-silica", "biziops"}
    assert all(d["gate"] == "needs_verified_receipt" for d in case["dependencies"].values())
    assert "PRIVATE" not in json.dumps(after["coordination"])
    changed, _ = scan(after, "b")
    assert len(changed["coordination"]["threads"][key]["history"]) == 2
    failed, _ = scan(changed, status="unavailable")
    assert failed["coordination"]["threads"][key]["state"] == "visibility_hold"
    assert not failed["coordination"]["focus"]
    gone, _ = scan(failed, visible=False)
    assert gone["coordination"]["threads"][key]["state"] == "verify_resolution"


def test_roles_and_focus():
    assert len(m.policies()) == 6
    assert "PublicEdge" in m.brief("pillars-infra/network-gitops")
    assert "配方" in m.brief("re8ch/comfy-cloud")
    assert "订单" in m.brief("re8ch/payment-audit-worker")
    assert "运营" in m.brief("re8ch/content-publishing-ops")
    state, _ = scan({})
    for n in range(10):
        state["repos"]["private"]["records"][f"pullRequests/{n+1}"] = dict(tags=["open_pr"],digest="a")
    m.update({},state)
    focus = state["coordination"]["focus"]["product/12"]
    assert set(focus) == {"12/issues/7"} | {f"12/pullRequests/{n+1}" for n in range(10)}
