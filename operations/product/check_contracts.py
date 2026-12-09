"""Check that native client projections match executable product contracts."""
import json
from pathlib import Path
ROOT=Path(__file__).resolve().parents[2]
PAIRS=[('runtime/8i/openapi.json','cli/8i/spec/agent.json'),('runtime/8i/stalwart-openapi.json','cli/8i/spec/stalwart.json')]
for producer,consumer in PAIRS:
    a=json.loads((ROOT/producer).read_text());b=json.loads((ROOT/consumer).read_text())
    if a!=b:raise SystemExit(f'contract projection differs: {consumer}')
    operations=[]
    for path,value in a['paths'].items():
        for method,operation in value.items():
            if method in {'get','post','put','patch','delete'}:
                operations.append(operation['operationId'])
                if not path.startswith('/v1/'):
                    raise SystemExit(f'non-versioned product operation: {path}')
    if len(operations)!=len(set(operations)):raise SystemExit('duplicate operation identifiers')
    print(f'{consumer}: {len(operations)} exact producer operations')
