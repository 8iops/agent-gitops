#!/usr/bin/env python3
"""Emit exact reviewed SQL only after a caller supplies its expected SHA256.
The platform's own preview planHash remains an additional apply precondition.
"""
from pathlib import Path
import argparse,hashlib,sys
p=argparse.ArgumentParser();p.add_argument('--expected-sql-sha256',required=True);a=p.parse_args()
raw=(Path(__file__).parent/'8i-database.sql').read_bytes()
if hashlib.sha256(raw).hexdigest()!=a.expected_sql_sha256:raise SystemExit('reviewed SQL hash mismatch; no plan emitted')
assert b'\nBEGIN;' not in raw and b'\nCOMMIT;' not in raw
sys.stdout.buffer.write(raw)
