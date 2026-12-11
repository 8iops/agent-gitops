"""Build the independently runnable Catalog projection in cloud CI."""
import os
from pathlib import Path
import subprocess

import pytest

ROOT = Path(__file__).resolve().parents[1]


@pytest.mark.skipif(os.environ.get("GITHUB_ACTIONS") != "true", reason="cloud image build")
def test_catalog_adapter_image():
    subprocess.run([
        "docker", "build", "--file", "runtime/8i/Dockerfile.catalog-adapter",
        "--tag", "catalog-adapter:ci", ".",
    ], cwd=ROOT, check=True, timeout=600)
