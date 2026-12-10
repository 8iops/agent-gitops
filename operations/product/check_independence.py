"""Reject executable coupling to the old shared host runtime in shipped 8i code."""
from pathlib import Path
import re
ROOT=Path(__file__).resolve().parents[2]
roots=[ROOT/'runtime/8i',ROOT/'runtime/stalwart-adapter',ROOT/'cli/8i/src']
failures=[]
for root in roots:
    if not root.is_dir():raise SystemExit('missing product source: '+str(root.relative_to(ROOT)))
    for path in root.rglob('*'):
        if not path.is_file() or path.suffix not in {'.go','.rs'} or path.name.endswith('_test.go'):
            continue
        text=path.read_text()
        if re.search(r'github\.com/[^\s"\']*/service-backend|exec\.Command\([^\n]*(?:tenant-mcp|kubectl|python)|Command::new\([^\n]*(?:tenant-mcp|kubectl|python)',text):
            failures.append(str(path.relative_to(ROOT)))
if failures:raise SystemExit('forbidden executable host dependency: '+', '.join(failures))
print('Product runtime and native CLI have no shared-host import or command dependency')
