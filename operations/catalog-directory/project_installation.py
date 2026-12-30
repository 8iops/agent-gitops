"""Render only metadata from the reviewed release revision for live projection."""
from pathlib import Path
import hashlib
import json
import subprocess

ROOT = Path(__file__).resolve().parents[2]
FILE = 'operations/catalog-directory/installed.json'


def project(revision: str, raw: bytes):
    publications = json.loads(raw)
    if not isinstance(publications, list) or len(raw) > 1024 * 1024:
        raise ValueError("invalid installation metadata")
    for item in publications:
        if not isinstance(item, dict) or set(item) != {
            'ownerOrganization', 'audiences', 'sequence', 'publication', 'requiredScopes'
        }:
            raise ValueError("unexpected installation fields")
        if item['ownerOrganization'] != '8iops' or item['audiences'] != ['re8ch']:
            raise ValueError("unapproved owner or consumer")
        tools = item['publication']['tools']
        if set(item['requiredScopes']) != {t['name'] for t in tools}:
            raise ValueError("invalid operation policy")
    return {
        'apiVersion': 'v1', 'kind': 'ConfigMap',
        'metadata': {
            'name': 'eighti-installed-catalog', 'namespace': 'tenant-infrastructure',
            'annotations': {
                'products.8iops.com/source-revision': revision,
                'products.8iops.com/manifest-sha256': hashlib.sha256(raw).hexdigest(),
            },
        },
        'data': {'installed.json': raw.decode()},
    }


if __name__ == '__main__':
    def git(*args):
        return subprocess.check_output(['git', *args], cwd=ROOT)
    sha = git('rev-parse', 'HEAD').decode().strip()
    print(json.dumps(project(sha, git('show', sha + ':' + FILE)), indent=2))
