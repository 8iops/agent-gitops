#!/usr/bin/env python3
"""Publish only public Actions task metadata, never logs or artifact contents."""
import datetime as dt
import json
from pathlib import Path
import subprocess
import sys

SOURCES = [('8iops/agent-gitops', 'agent-town-task.yml'), ('re8ch/service-backend', 'agent-federation-task.yml')]

def collect():
    runs, errors = [], []
    for repo, workflow in SOURCES:
        response = subprocess.run(['gh', 'api', f'repos/{repo}/actions/workflows/{workflow}/runs?per_page=100'], capture_output=True, text=True)
        if response.returncode:
            errors.append(repo + ': task metadata unavailable')
            continue
        for value in json.loads(response.stdout)['workflow_runs']:
            title = value.get('display_title', '')
            if not (title.startswith('AgentTown ') or 'agenttown-' in title):
                continue
            runs.append({k: value.get(k) for k in ['id', 'run_number', 'display_title', 'status', 'conclusion', 'html_url']} | {'repository': {'full_name': repo}})
    return {'schemaVersion': 1, 'generatedAt': dt.datetime.now(dt.timezone.utc).isoformat(), 'runs': sorted(runs, key=lambda x: x['id'], reverse=True), 'errors': errors}

if __name__ == '__main__':
    Path(sys.argv[1]).write_text(json.dumps(collect(), ensure_ascii=False) + '\n')
