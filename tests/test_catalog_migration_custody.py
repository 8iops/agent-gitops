"""Source custody invariants; real SQL execution is the required CI job."""
import ast
import hashlib
import json
from pathlib import Path

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[1]
MIGRATIONS = ROOT / "operations/migrations"
DIRECTORIES = ("catalog-audience-v3", "catalog-notifications-v1")
REVISION = "532ff20a7c1f7d42a4a40dc342d67351a66080a6"

def sha(data):
    return hashlib.sha256(data).hexdigest()

def test_fixed_origin_and_sql_resource_bytes_preserved():
    custody = json.loads((MIGRATIONS / "source-custody.json").read_text())
    assert custody["sourceRepository"] == "re8ch/identity-gitops"
    assert custody["sourceRevision"] == REVISION
    for path in custody["immutableSQLAndResources"]:
        data = (ROOT / path).read_bytes()
        assert sha(data) == custody["originalFilesSHA256"][path]
    for name in DIRECTORIES:
        sql = (MIGRATIONS / name / "migration.sql").read_bytes()
        docs = [v for v in yaml.safe_load_all((MIGRATIONS / name / "resources.yaml").read_text()) if v]
        packaged = [v["data"]["migration.sql"] for v in docs
                    if v["kind"] == "ConfigMap" and "migration.sql" in v.get("data", {})]
        assert len(packaged) == 1
        assert packaged[0].encode() == sql

def test_historical_v2_fixture_is_complete_and_locked():
    custody = json.loads((MIGRATIONS / "source-custody.json").read_text())
    fixture = custody["historicalV2Fixture"]
    data = (ROOT / fixture["path"]).read_bytes()
    assert sha(data) == fixture["sha256"]
    assert b"mcp_server_revisions" in data and b"claim_mcp_catalog_projection_events" in data
    assert fixture["configMapName"] == "supabase-billing-dynamic-mcp-catalog-v2"

@pytest.mark.parametrize("name", DIRECTORIES)
def test_verifiers_use_only_owned_history_and_local_postgres(name):
    source = (MIGRATIONS / name / "verify_local.py").read_text()
    ast.parse(source)
    assert "fixtures/catalog-v2.sql" in source
    assert "identity-gitops" not in source and "billing-runtime-authority-migrations.yaml" not in source
    assert "clusters/re8ch" not in source and "git show" not in source
    assert "'docker','run'" in source and "'docker','rm','-f',name" in source
    # The notification listener exposes only an ephemeral loopback port.
    if name == "catalog-notifications-v1":
        assert "'127.0.0.1::5432'" in source
    assert "DATABASE_URL" not in source

def test_historical_jobs_are_not_added_to_delivery_or_handoff():
    root = yaml.safe_load((ROOT / "clusters/re8ch/kustomization.yaml").read_text())
    assert all("operations/migrations" not in str(x) for x in root.get("resources", []))
    for path in (ROOT / "contracts").rglob("*.yaml"):
        contract = yaml.safe_load(path.read_text())
        assert "operations/migrations/" not in str(contract.get("spec", {}).get("source", {}).get("path", ""))
    v3 = (MIGRATIONS / "catalog-audience-v3/migration.sql").read_text().lower()
    assert "revoke all" in v3
    readme = (MIGRATIONS / "catalog-audience-v3/README.md").read_text()
    assert "Do not replay" in readme and "already" in readme
    assert "operations/catalog-handoff/" in readme

def test_real_postgres_job_is_required_by_existing_aggregate():
    workflow = yaml.safe_load((ROOT / ".github/workflows/validate.yml").read_text())
    render = workflow["jobs"]["render"]
    assert "catalog-migrations" in render["needs"]
    gate = next(s for s in render["steps"] if s.get("env", {}).get("CATALOG_MIGRATIONS_RESULT"))
    assert gate["env"]["CATALOG_MIGRATIONS_RESULT"] == "${{ needs.catalog-migrations.result }}"
    assert gate["run"] == 'test "$CATALOG_MIGRATIONS_RESULT" = success'
    job = workflow["jobs"]["catalog-migrations"]
    assert job["permissions"] == {"contents": "read"}
    commands = "\n".join(s.get("run", "") for s in job["steps"])
    for name in DIRECTORIES:
        assert f"python operations/migrations/{name}/verify_local.py" in commands
    assert "tests/test_catalog_migration_custody.py" in commands
    assert "checkout" in str(job)
    assert "identity-gitops" not in commands and "git fetch" not in commands

def test_catalog_source_custody_does_not_claim_physical_db_transfer():
    ownership = json.loads((ROOT / "api/ownership.json").read_text())
    catalog = next(c for c in ownership["components"] if c["id"] == "catalog-authority")
    assert catalog["currentMigrationSourceCustodian"] == "8iops/agent-gitops"
    assert catalog["canonicalIdentityAuthority"] == "pg-identity"
    assert catalog["databaseObjectOwnerTransfer"] == "separate governed operations/catalog-handoff receipt required"
    assert ownership["authorityChanges"] is False

