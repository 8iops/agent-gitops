"""Fixture installations for tests that replay authenticated product workflows."""
from pathlib import Path
import sys
import pytest


@pytest.fixture(autouse=True)
def example_installations():
    sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'runtime/agent-town'))
    try:
        import owner_edits
        previous = owner_edits.PRODUCTS.copy()
        owner_edits.PRODUCTS.clear()
        for rid, name in [(1482162258, 'mobile-device-remote-operations'), (1386797500, 'user-hub'),
                          (1461281689, 'Emprico'), (1427102412, 'comfy-cloud')]:
            owner_edits.register(f're8ch/id-{rid}', f're8ch/{name}')
    finally:
        sys.path.pop(0)
    try:
        yield
    finally:
        owner_edits.PRODUCTS.clear()
        owner_edits.PRODUCTS.update(previous)
