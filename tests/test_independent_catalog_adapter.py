"""Build the independently runnable Catalog projection in cloud CI."""
import os
from pathlib import Path
import subprocess
import sys

import pytest

ROOT = Path(__file__).resolve().parents[1]


@pytest.mark.skipif(os.environ.get("GITHUB_ACTIONS") != "true", reason="cloud image build")
def test_catalog_adapter_image():
    source = (ROOT / "runtime/8i/Dockerfile.catalog-adapter").read_text()
    pinned = source.splitlines()[0].split()[2]
    image = subprocess.check_output(
        [sys.executable, ROOT / "operations/ci_image.py", pinned], text=True,
    ).strip()
    subprocess.run([
        "docker", "build", "--file", "-",
        "--tag", "catalog-adapter:ci", ".",
    ], input=source.replace(pinned, image, 1), text=True, cwd=ROOT, check=True, timeout=600)
