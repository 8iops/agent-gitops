#!/usr/bin/env python3
"""Supplier probes for town measurement (docs/TOWN-MEASUREMENT.md).

Each supplier target is read only through its public interface. Target URLs
come from the TOWN_SUPPLIER_TARGETS environment variable (a repository
variable), never from source, so no endpoint or topology lands in Git:

  {"re8ch-cluster": {"idp": {"kind": "oidc", "issuer": "https://..."}},
   "atlantic": {"mail": {"kind": "http", "url": "https://..."}}}

  town.py supplier --out supplier.jsonl
  town.py report --supplier supplier.jsonl --out town.md
"""

from __future__ import annotations

import argparse
import datetime as dt
import json
import os
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

SCHEMA = "rsi.8iops.dev/supplier-record/v1alpha1"
CUSTOMER_SCHEMA = "rsi.8iops.dev/customer-record/v1alpha1"
LATENCY_BUCKETS = (0.25, 1.0, 3.0)


def bucket(seconds: float | None) -> str | None:
    if seconds is None:
        return None
    for limit in LATENCY_BUCKETS:
        if seconds <= limit:
            return f"<={limit}s"
    return f">{LATENCY_BUCKETS[-1]}s"


def fetch(url: str, timeout: float = 10.0, opener=urllib.request.urlopen):
    """Return (status, body, seconds). status is None on transport failure."""
    start = time.monotonic()
    try:
        req = urllib.request.Request(url, headers={"User-Agent": "town-measurement"})
        with opener(req, timeout=timeout) as response:
            body = response.read(1 << 20)
            return response.status, body, time.monotonic() - start
    except urllib.error.HTTPError as err:
        return err.code, b"", time.monotonic() - start
    except Exception:
        return None, b"", time.monotonic() - start


def status_class(status: int | None) -> str:
    return "transport" if status is None else f"{status // 100}xx"


def probe_oidc(issuer: str, fetcher=fetch) -> list[dict]:
    status, body, seconds = fetcher(issuer.rstrip("/") + "/.well-known/openid-configuration")
    records = [{"check": "oidc-discovery", "ok": status == 200, "status": status_class(status), "latency": bucket(seconds)}]
    jwks_uri = None
    if status == 200:
        try:
            jwks_uri = json.loads(body).get("jwks_uri")
        except ValueError:
            records[0]["ok"] = False
    if not jwks_uri:
        records.append({"check": "oidc-jwks", "ok": False, "status": "skipped", "latency": None})
        return records
    status, body, seconds = fetcher(jwks_uri)
    ok = False
    if status == 200:
        try:
            ok = bool(json.loads(body).get("keys"))
        except ValueError:
            ok = False
    records.append({"check": "oidc-jwks", "ok": ok, "status": status_class(status), "latency": bucket(seconds)})
    return records


def probe_http(url: str, fetcher=fetch) -> list[dict]:
    status, _, seconds = fetcher(url)
    return [{"check": "http", "ok": status is not None and 200 <= status < 400,
             "status": status_class(status), "latency": bucket(seconds)}]


PROBES = {"oidc": lambda t, f: probe_oidc(t["issuer"], f), "http": lambda t, f: probe_http(t["url"], f)}


def collect_supplier(targets: dict, day: str, fetcher=fetch) -> list[dict]:
    out = []
    for party, capabilities in sorted(targets.items()):
        for capability, target in sorted(capabilities.items()):
            probe = PROBES.get(target.get("kind"))
            results = probe(target, fetcher) if probe else [
                {"check": "config", "ok": False, "status": "unknown-kind", "latency": None}]
            for r in results:
                out.append({"schema": SCHEMA, "day": day, "party": party, "capability": capability, **r})
    return out


def render_report(records: list[dict]) -> str:
    lines = ["## Suppliers", ""]
    if not records:
        return "\n".join(lines + ["No supplier targets configured.", ""])
    lines += ["| Party | Capability | Check | OK | Status | Latency |", "| --- | --- | --- | --- | --- | --- |"]
    for r in records:
        lines.append(f"| {r['party']} | {r['capability']} | {r['check']} | {'yes' if r['ok'] else 'no'} "
                     f"| {r['status']} | {r['latency'] or '-'} |")
    return "\n".join(lines + [""])


ROOT = Path(__file__).resolve().parents[2]


def collect_customer(day: str, root: Path = ROOT) -> list[dict]:
    """One record per customer: 8i acceptance gates passed out of total."""
    gates = json.loads((root / "product/release-acceptance.json").read_text())["gates"]
    customers = json.loads((root / "customers/customers.json").read_text())["customers"]
    passed = [g["id"] for g in gates if g.get("state") == "passed" and g.get("evidence")]
    return [{"schema": CUSTOMER_SCHEMA, "day": day, "party": c["id"], "product": "8i",
             "gatesPassed": len(passed), "gatesTotal": len(gates), "passed": passed,
             "reporting": bool(c.get("reporting", {}).get("enabled"))} for c in customers]


def render_customers(records: list[dict]) -> str:
    lines = ["## Customers", "", "| Customer | Product | Gates passed | Reporting |", "| --- | --- | --- | --- |"]
    for r in records:
        lines.append(f"| {r['party']} | {r['product']} | {r['gatesPassed']}/{r['gatesTotal']} | {'yes' if r['reporting'] else 'no'} |")
    return "\n".join(lines + [""])


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = parser.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("supplier")
    p.add_argument("--out", type=Path, required=True)
    p = sub.add_parser("customer")
    p.add_argument("--out", type=Path, required=True)
    p = sub.add_parser("report")
    p.add_argument("--supplier", type=Path)
    p.add_argument("--customer", type=Path)
    p.add_argument("--out", type=Path, required=True)
    args = parser.parse_args(argv)
    if args.cmd == "supplier":
        targets = json.loads(os.environ.get("TOWN_SUPPLIER_TARGETS") or "{}")
        day = dt.datetime.now(dt.timezone.utc).date().isoformat()
        records = collect_supplier(targets, day)
        args.out.write_text("".join(json.dumps(r, sort_keys=True) + "\n" for r in records))
        print(f"supplier: wrote {len(records)} record(s)", file=sys.stderr)
    elif args.cmd == "customer":
        day = dt.datetime.now(dt.timezone.utc).date().isoformat()
        records = collect_customer(day)
        args.out.write_text("".join(json.dumps(r, sort_keys=True) + "\n" for r in records))
    else:
        records = []
        if args.supplier and args.supplier.exists():
            records = [json.loads(l) for l in args.supplier.read_text().splitlines() if l.strip()]
        text = render_report(records)
        if args.customer and args.customer.exists():
            text += "\n" + render_customers([json.loads(l) for l in args.customer.read_text().splitlines() if l.strip()])
        args.out.write_text(text)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
