"""Guard actual migration bytes before any production governance preview."""
import hashlib
import subprocess
import sys
from pathlib import Path
ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT/'operations/customers/re8ch/generate-catalog-plan.py'
PLAN = SCRIPT.with_name('8i-catalog.sql')

def test_catalog_plan_hash_fence_emits_exact_reviewed_bytes_only():
    raw = PLAN.read_bytes()
    digest = hashlib.sha256(raw).hexdigest()
    accepted = subprocess.run([sys.executable,str(SCRIPT),'--expected-sql-sha256',digest],capture_output=True)
    assert accepted.returncode == 0 and accepted.stdout == raw
    rejected = subprocess.run([sys.executable,str(SCRIPT),'--expected-sql-sha256','0'*64],capture_output=True)
    assert rejected.returncode != 0 and rejected.stdout == b''
    assert subprocess.run([sys.executable,str(SCRIPT),'--check'],capture_output=True).returncode == 0
