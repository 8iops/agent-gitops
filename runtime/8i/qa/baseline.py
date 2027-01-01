"""Require successful, non-skipped product scenarios once per revision."""
import collections
import json
import subprocess
import sys
from pathlib import Path
from xml.etree import ElementTree

ROOT = Path(__file__).resolve().parents[1]


def verify(folder):
    scenarios = json.loads((ROOT / "qa/scenarios.json").read_text())["scenarios"]
    passed = collections.Counter()
    with (folder / "go.jsonl").open() as rows:
        for line in rows:
            event = json.loads(line)
            if event.get("Action") == "pass" and event.get("Test"):
                passed[event["Test"]] += 1
    for test in ElementTree.parse(folder / "pytest.xml").iter("testcase"):
        if not any(test.find(tag) is not None for tag in ("skipped", "error", "failure")):
            passed[test.attrib["name"]] += 1
    if len(set(scenarios.values())) != len(scenarios):
        raise ValueError("duplicate scenario binding")
    for label, name in scenarios.items():
        if passed[name] != 1:
            raise ValueError(f"{label}: expected one passing {name}, got {passed[name]}")
    revision = subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=ROOT, text=True).strip()
    print(json.dumps(dict(revision=revision, passed=list(scenarios))))


if __name__ == "__main__":
    verify(Path(sys.argv[1]))
