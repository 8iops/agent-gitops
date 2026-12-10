import importlib.util
import json
from pathlib import Path

spec = importlib.util.spec_from_file_location(
    "town", Path(__file__).resolve().parents[1] / "operations" / "rsi" / "town.py")
town = importlib.util.module_from_spec(spec)
spec.loader.exec_module(town)


def fake(responses):
    def fetcher(url):
        return responses[url]
    return fetcher


def test_oidc_healthy_records_discovery_and_jwks():
    f = fake({"https://idp/.well-known/openid-configuration": (200, json.dumps({"jwks_uri": "https://idp/jwks"}).encode(), 0.1),
              "https://idp/jwks": (200, b'{"keys":[{"kid":"a"}]}', 0.5)})
    recs = town.probe_oidc("https://idp/", f)
    assert [(r["check"], r["ok"], r["latency"]) for r in recs] == [
        ("oidc-discovery", True, "<=0.25s"), ("oidc-jwks", True, "<=1.0s")]


def test_oidc_empty_jwks_is_not_ok_and_transport_failure_skips_jwks():
    f = fake({"https://idp/.well-known/openid-configuration": (200, b'{"jwks_uri":"https://idp/jwks"}', 0.1),
              "https://idp/jwks": (200, b'{"keys":[]}', 0.1)})
    assert town.probe_oidc("https://idp", f)[1]["ok"] is False
    f = fake({"https://idp/.well-known/openid-configuration": (None, b"", 10.0)})
    recs = town.probe_oidc("https://idp", f)
    assert recs[0]["status"] == "transport" and recs[1]["status"] == "skipped"


def test_records_never_contain_urls():
    f = fake({"https://mail/health": (503, b"", 4.0)})
    recs = town.collect_supplier({"atlantic": {"mail": {"kind": "http", "url": "https://mail/health"}}}, "2026-12-10", f)
    assert recs[0]["ok"] is False and recs[0]["status"] == "5xx" and recs[0]["latency"] == ">3.0s"
    assert "https://" not in json.dumps(recs)


def test_unknown_kind_and_empty_report():
    recs = town.collect_supplier({"x": {"y": {"kind": "nope"}}}, "2026-12-10")
    assert recs[0]["status"] == "unknown-kind"
    assert "No supplier targets" in town.render_report([])


def test_customer_gates_count_only_passed_with_evidence(tmp_path):
    (tmp_path / "product").mkdir(); (tmp_path / "customers").mkdir()
    (tmp_path / "product/release-acceptance.json").write_text(json.dumps({"gates": [
        {"id": "a", "state": "passed", "evidence": "https://x"}, {"id": "b", "state": "passed", "evidence": None},
        {"id": "c", "state": "open", "evidence": None}]}))
    (tmp_path / "customers/customers.json").write_text(json.dumps({"customers": [{"id": "re8ch", "reporting": {"enabled": True}}]}))
    rec = town.collect_customer("2026-12-11", tmp_path)[0]
    assert (rec["gatesPassed"], rec["gatesTotal"], rec["passed"]) == (1, 3, ["a"])
    assert "1/3" in town.render_customers([rec])


def test_repository_gates_have_unique_ids():
    recs = town.collect_customer("2026-12-11")
    assert recs and all(r["gatesTotal"] == 12 for r in recs)
