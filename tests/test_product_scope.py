import os
import subprocess
import sys
import pytest


@pytest.mark.parametrize("rid,path", [
    (92877355, "src/deep/nested/module.ts"),
    (1482162258, "agent/operations.js"),
    (1386797500, "scripts/example.cjs"),
    (1461281689, "scripts/sample.py"),
    (1427102412, "internal/cloud/server.go"),
])
def test_bound_product(rid, path):
    env = dict(os.environ, GITHUB_REPOSITORY_ID=str(rid),
               GITHUB_REPOSITORY="re8ch/example", OWNER_PRODUCT="1")
    subprocess.run([sys.executable, "-c", """
import sys
from product.github_apps import owner_queue as q, repair_publish as p
from owner_edits import permitted
assert p.allowed(sys.argv[1]) and permitted(q.SCOPE, sys.argv[1])
assert 'owner:"re8ch",name:"example"' in q.QUERY
assert q.projects() == {'8i:product'}
for bad in ['scripts/../x.py','scripts/publish_data.py','internal/cloud/catalog.go',
            'infra/keys.py','.github/workflows/x.yml','scripts/env.sh']:
    assert not p.allowed(bad)
""", path], check=True, env=env)
