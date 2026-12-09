#!/usr/bin/env python3
"""Export input schemas from actual pinned producer SDK registration, never structs."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile

ROOT = Path(__file__).resolve().parent
MODULE = "platform/apps/tenant-mcp"
NAMES = {"dynamic_skill_search", "dynamic_skill_load", "dynamic_skill_submit",
         "agent_directory_list", "agent_session_describe"}
SEMANTIC_TESTS = ("TestMCPIdentityAndDynamicSkill|TestMCPPersonalSkillCannotBeLoadedByAnotherAuthenticatedUser|"
                  "TestAgentDirectoryListUsesActiveOrganizationAndSafeProjection|"
                  "TestRealMCPSessionToolCallPublishesTemporaryAgent|TestSecondRealMCPSessionSeesCoworkerInDirectory|"
                  "TestTenantDraftReviewAndIsolation|TestPersonalSkillFollowsIdentityAcrossConnections")

def safe_env():
    return {k: os.environ[k] for k in ("PATH", "HOME", "TMPDIR", "SYSTEMROOT", "GOTOOLCHAIN", "GOCACHE", "GOPATH") if k in os.environ}

def verify_source(source):
    source = Path(source).resolve()
    lock = json.loads((ROOT / "source-lock.json").read_text())
    revision = subprocess.check_output(["git", "-C", str(source), "rev-parse", "HEAD"], text=True).strip()
    if revision != lock["revision"]:
        raise ValueError("source must be the exact locked producer revision")
    if subprocess.check_output(["git", "-C", str(source), "status", "--porcelain"], text=True).strip():
        raise ValueError("producer checkout must be clean")
    for name, digest in lock["sources"].items():
        if hashlib.sha256((source / name).read_bytes()).hexdigest() != digest:
            raise ValueError("producer source hash mismatch: " + name)
    if lock["sdk"] != {"module": "github.com/modelcontextprotocol/go-sdk", "version": "v1.7.0"}:
        raise ValueError("reviewed SDK dependency changed")
    if "github.com/modelcontextprotocol/go-sdk v1.7.0" not in (source / MODULE / "go.mod").read_text():
        raise ValueError("source SDK dependency differs from lock")
    return source

def prepare(source, temporary):
    source = verify_source(source)
    temporary = Path(temporary)
    module = temporary / "producer-module"
    shutil.copytree(source / MODULE, module)
    shutil.copyfile(ROOT / "qa/producer_contract_test.go.txt", module / "agent_contract_projection_test.go")
    binary = temporary / "producer-tests"
    subprocess.run(["go", "test", "-c", "-o", str(binary), "."], cwd=module, env=safe_env(), check=True, timeout=600)
    return module, binary

def run_semantics(binary, cwd):
    names = set(SEMANTIC_TESTS.split("|"))
    listing = subprocess.check_output([str(binary), "-test.list=^(" + SEMANTIC_TESTS + ")$"],
                                      cwd=cwd, env=safe_env(), text=True, timeout=30)
    present = {line.strip() for line in listing.splitlines() if line.startswith("Test")}
    if present != names:
        raise ValueError("required producer semantic tests missing: " + str(sorted(names - present)))
    result = subprocess.run([str(binary), "-test.run=^(" + SEMANTIC_TESTS + ")$", "-test.count=1", "-test.v"],
                            cwd=cwd, env=safe_env(), check=True, capture_output=True, text=True, timeout=120)
    passed = {line.split()[2] for line in result.stdout.splitlines() if line.startswith("--- PASS: ")}
    if not names <= passed:
        raise ValueError("required producer tests did not each pass (skip is not pass): " + str(sorted(names - passed)))
    return sorted(passed & names)

def export(binary, destination, cwd):
    env = safe_env()
    env["AGENT_CONTRACT_EXPORT"] = str(destination)
    subprocess.run([str(binary), "-test.run=^TestExportAgentContract$", "-test.count=1"],
                   cwd=cwd, env=env, check=True, timeout=60)
    tools = json.loads(Path(destination).read_text())
    if {t["name"] for t in tools} != NAMES or len(tools) != len(NAMES):
        raise ValueError("actual SDK tool selection changed")
    return json.dumps(tools, indent=2, ensure_ascii=False) + "\n"

def main():
    p = argparse.ArgumentParser()
    p.add_argument("--source", required=True, type=Path)
    p.add_argument("--write", action="store_true", help="refresh only the export/hash at the already locked source")
    args = p.parse_args()
    with tempfile.TemporaryDirectory(prefix="agent-contract-") as work:
        module, binary = prepare(args.source, work)
        output = export(binary, Path(work) / "tools.json", module)
        lock = json.loads((ROOT / "source-lock.json").read_text())
        if args.write:
            (ROOT / "source-tools.json").write_text(output)
            lock["exportSHA256"] = hashlib.sha256(output.encode()).hexdigest()
            (ROOT / "source-lock.json").write_text(json.dumps(lock, indent=2) + "\n")
        else:
            if (ROOT / "source-tools.json").read_text() != output:
                raise ValueError("actual producer SDK registration differs from the checked-in export")
        run_semantics(binary, module)
    print("Verified exact-source SDK export and isolated producer semantic tests; not real OAuth.")

if __name__ == "__main__":
    main()

