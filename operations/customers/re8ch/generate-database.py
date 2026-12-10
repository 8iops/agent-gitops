#!/usr/bin/env python3
"""Pin the exact product DDL; transaction authority belongs to governance API."""
from pathlib import Path
import hashlib,sys
root=Path(__file__).resolve().parents[3]
source=root/'runtime/8i/migrations/001_product.sql'
if '--source' in sys.argv: source=Path(sys.argv[sys.argv.index('--source')+1])
raw=source.read_bytes();ddl=raw.decode().splitlines()
assert ddl.count('BEGIN;')==1 and ddl.count('COMMIT;')==1
body='\n'.join(x for x in ddl if x not in ('BEGIN;','COMMIT;') and not x.startswith('--') and x != 'CREATE SCHEMA IF NOT EXISTS eighti;')+'\n'
prefix=(Path(__file__).parent/'roles-before.sql').read_text()
suffix=(Path(__file__).parent/'roles-after.sql').read_text()
output='-- Generated customer bootstrap; execute through governance API in ONE transaction.\n-- Product DDL SHA256: '+hashlib.sha256(raw).hexdigest()+'\n'+prefix+body+suffix
p=Path(__file__).parent/'8i-database.sql'
if '--check' in sys.argv:assert p.read_text()==output
else:p.write_text(output)
