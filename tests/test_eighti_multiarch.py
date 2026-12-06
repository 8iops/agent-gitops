import hashlib
import importlib.util
import json
from pathlib import Path
import pytest
import yaml
ROOT=Path(__file__).resolve().parents[1]
s=importlib.util.spec_from_file_location('runtime_manifest',ROOT/'operations/product/runtime_manifest.py');m=importlib.util.module_from_spec(s);s.loader.exec_module(m)

def fixture(platforms=('amd64','arm64')):
 raw=json.dumps({'schemaVersion':2,'mediaType':'application/vnd.oci.image.index.v1+json','manifests':[{'platform':{'os':'linux','architecture':p},'digest':'sha256:'+str(i+1)*64} for i,p in enumerate(platforms)]},separators=(',',':')).encode();digest='sha256:'+hashlib.sha256(raw).hexdigest();return {'containerimage.digest':digest,'containerimage.descriptor':{'digest':digest,'mediaType':'application/vnd.oci.image.index.v1+json'}},raw

def test_actual_index_bytes_and_platform_identity():
 meta,raw=fixture();assert m.validate(meta,raw)['supportedPlatforms']==['linux/amd64','linux/arm64'];assert m.validate(meta,raw+b'\n')['image'].endswith(meta['containerimage.digest'])
 with pytest.raises(ValueError):m.validate(meta,raw+b' ')

@pytest.mark.parametrize('platforms',[('amd64',),('arm64',),('amd64','amd64'),('amd64','arm64','unknown'),('amd64','s390x')])
def test_missing_duplicate_or_unreviewed_platform_rejected(platforms):
 with pytest.raises(ValueError):m.validate(*fixture(platforms))

def test_real_dockerfile_cross_builds_without_qemu():
 text=(ROOT/'runtime/8i/Dockerfile').read_text();assert text.startswith('FROM --platform=$BUILDPLATFORM ');assert 'ARG TARGETOS' in text and 'ARG TARGETARCH' in text;assert 'CGO_ENABLED=0 GOOS="$TARGETOS" GOARCH="$TARGETARCH" go build' in text;assert text.split('FROM scratch')[1].count('RUN ')==0

def test_release_verifies_both_children_before_attestation():
 w=yaml.safe_load((ROOT/'.github/workflows/8i-runtime-release.yml').read_text());steps=w['jobs']['release']['steps'];build=next(i for i,v in enumerate(steps) if v.get('id')=='image');attest=next(i for i,v in enumerate(steps) if v.get('uses','').startswith('actions/attest-build-provenance@'));assert build<attest
 run=steps[build]['run'];assert '--platform linux/amd64,linux/arm64' in run and '--push .' in run;assert 'runtime_manifest.py' in run and '--metadata-file' in run;assert 'docker inspect' not in run;assert 'setup-qemu' not in str(steps)
 assert steps[attest]['with']['subject-digest']=='${{ steps.image.outputs.digest }}'
