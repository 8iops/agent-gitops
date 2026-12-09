"""Validate the publisher's actual index before attesting its source."""
import argparse
import hashlib
import json
from pathlib import Path
import re
INDEX_TYPES = {'application/vnd.oci.image.index.v1+json','application/vnd.docker.distribution.manifest.list.v2+json'}

def validate(metadata, raw):
    digest=metadata.get('containerimage.digest','')
    if not re.fullmatch(r'sha256:[a-f0-9]{64}',digest):raise ValueError('invalid published index identity')
    descriptor=metadata.get('containerimage.descriptor',{})
    if descriptor.get('digest')!=digest or descriptor.get('mediaType') not in INDEX_TYPES:raise ValueError('publisher did not produce the declared multiarchitecture index')
    # Buildx raw output may terminate its exact registry bytes with one newline.
    if digest not in {'sha256:'+hashlib.sha256(b).hexdigest() for b in (raw,raw.removesuffix(b'\n'))}:raise ValueError('registry index bytes differ from the published digest')
    manifest=json.loads(raw)
    if manifest.get('schemaVersion')!=2 or manifest.get('mediaType') not in INDEX_TYPES:raise ValueError('registry object is not an image index')
    entries=manifest.get('manifests',[]);platforms=[];digests=[]
    for entry in entries:
        platform=entry.get('platform',{});name=platform.get('os','')+'/'+platform.get('architecture','');leaf=entry.get('digest','')
        if not re.fullmatch(r'sha256:[a-f0-9]{64}',leaf):raise ValueError('invalid child identity')
        platforms.append(name);digests.append(leaf)
    if sorted(platforms)!=['linux/amd64','linux/arm64'] or len(set(digests))!=2:raise ValueError('exact amd64 and arm64 children are required')
    return {'image':'ghcr.io/8iops/8i-runtime@'+digest,'supportedPlatforms':sorted(platforms),'platformManifests':[{'platform':p,'digest':d} for p,d in sorted(zip(platforms,digests))]}

def main():
    p=argparse.ArgumentParser();p.add_argument('--metadata',type=Path,required=True);p.add_argument('--manifest',type=Path,required=True);p.add_argument('--output',type=Path,required=True);a=p.parse_args();result=validate(json.loads(a.metadata.read_text()),a.manifest.read_bytes());a.output.write_text(json.dumps(result,indent=2)+'\n')
if __name__=='__main__':main()
