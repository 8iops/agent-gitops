import hashlib
import json
import copy
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[1]


def test_main_retirement_only_stops_existing_execution():
    patches = list(yaml.safe_load_all((ROOT / 'clusters/re8ch/stalwart-main-retirement-patch.yaml').read_text()))
    expected = {('StatefulSet', 'stalwart-flk'), ('StatefulSet', 'stalwart-idp-flk'),
                ('Deployment', 'stalwart-webmail'), ('CronJob', 'stalwart-cloudflare-token-sync'),
                ('CronJob', 'stalwart-mailbox-provisioner')}
    assert {(p['kind'], p['metadata']['name']) for p in patches} == expected
    for patch in patches:
        assert patch['metadata']['namespace'] == 'mail-system'
        assert patch['spec'] == ({'suspend': True} if patch['kind'] == 'CronJob' else {'replicas': 0})


def test_mail_transfer_preserves_exact_accepted_objects_and_manager():
    transfer = json.loads((ROOT / 'operations/releases/authority-transfers.json').read_text())['mail-system']
    source = (ROOT / transfer['sourcePath']).read_bytes()
    assert 'sha256:' + hashlib.sha256(source).hexdigest() == transfer['sourceDigest']
    original = list(yaml.safe_load_all(source))
    target = list(yaml.safe_load_all((ROOT / 'releases/agent-runtime-domain-mail-system/resources.yaml').read_text()))
    expected = copy.deepcopy(original)
    webmail = next(obj for obj in expected if obj['kind'] == 'Deployment' and obj['metadata']['name'] == 'stalwart-webmail')
    env = webmail['spec']['template']['spec']['containers'][0]['env']
    env.insert(0, env.pop(next(i for i, item in enumerate(env) if item['name'] == 'OAUTH_ONLY')))
    env.insert(1, {'name': 'SESSION_SECRET', 'valueFrom': {'secretKeyRef': {
        'name': 'stalwart-webmail-session', 'key': 'session-secret'}}})
    # Reviewed post-transfer change: keep SSO and expose app-password login.
    next(item for item in env if item['name'] == 'OAUTH_ONLY')['value'] = 'false'
    # Reviewed post-transfer contract correction: use authenticated DAV discovery,
    # not a mailbox local part that may refer to a different provider account.
    discovery = yaml.safe_load((ROOT / 'clusters/re8ch/stalwart-client-discovery-patch.yaml').read_text())
    access = next(obj for obj in expected if obj['kind'] == 'ConfigMap' and obj['metadata']['name'] == 'stalwart-bot-access-contract')
    access['data'].update(discovery['data'])
    # Reviewed production migration phase: start the verified v1 target after
    # the official converter completed and the marker was written.
    source_upgrade = yaml.safe_load((ROOT / 'clusters/re8ch/stalwart-v01627-production-patch.yaml').read_text())
    stalwart = next(obj for obj in expected if obj['kind'] == 'StatefulSet' and obj['metadata']['name'] == 'stalwart-flk')
    stalwart['spec']['replicas'] = source_upgrade['spec']['replicas']
    stalwart['spec']['template']['metadata']['annotations'].update(
        source_upgrade['spec']['template']['metadata']['annotations'])
    stalwart['spec']['template']['spec']['containers'][0]['image'] = (
        source_upgrade['spec']['template']['spec']['containers'][0]['image'])
    next(item for item in stalwart['spec']['template']['spec']['initContainers']
         if item['name'] == 'wait-for-migration')['args'] = (
             source_upgrade['spec']['template']['spec']['initContainers'][0]['args'])
    volumes = stalwart['spec']['template']['spec']['volumes']
    data_index = next(i for i, item in enumerate(volumes) if item['name'] == 'data')
    data_volume = volumes.pop(data_index)
    data_volume['persistentVolumeClaim'] = (
        source_upgrade['spec']['template']['spec']['volumes'][0]['persistentVolumeClaim'])
    volumes.insert(0, data_volume)
    config_patch = yaml.safe_load((ROOT / 'clusters/re8ch/stalwart-v1-config-patch.yaml').read_text())
    config = next(obj for obj in expected if obj['kind'] == 'ConfigMap' and obj['metadata']['name'] == 'stalwart-config')
    config['data'].update(config_patch['data'])
    for patch_name in (
        'stalwart-unified-identity-trust-patch.yaml',
        'stalwart-userhub-trust-patch.yaml',
    ):
        trust_patch = yaml.safe_load((ROOT / 'clusters/re8ch' / patch_name).read_text())
        trust_config = next(
            obj for obj in expected
            if obj['kind'] == 'ConfigMap'
            and obj['metadata']['name'] == trust_patch['metadata']['name']
        )
        trust_config['data'].update(trust_patch['data'])
    reconciler_patch = yaml.safe_load(
        (ROOT / 'clusters/re8ch/stalwart-oidc-reconciler-patch.yaml').read_text()
    )
    provisioner = next(
        obj for obj in expected
        if obj['kind'] == 'CronJob' and obj['metadata']['name'] == 'stalwart-mailbox-provisioner'
    )
    pod = provisioner['spec']['jobTemplate']['spec']['template']['spec']
    patch_pod = reconciler_patch['spec']['jobTemplate']['spec']['template']['spec']
    container = next(item for item in pod['containers'] if item['name'] == 'provision')
    patch_container = patch_pod['containers'][0]
    container['command'] = patch_container['command']
    container['args'] = patch_container['args']
    container['volumeMounts'].insert(0, patch_container['volumeMounts'][0])
    pod['volumes'].insert(0, patch_pod['volumes'][0])
    device_route_patch = yaml.safe_load((ROOT / 'clusters/re8ch/stalwart-device-route-patch.yaml').read_text())
    assert device_route_patch == [{
        'op': 'add',
        'path': '/spec/rules/1/matches/3',
        'value': {'path': {'type': 'PathPrefix', 'value': '/device'}},
    }]
    route = next(obj for obj in expected if obj['kind'] == 'HTTPRoute' and obj['metadata']['name'] == 'stalwart-idp-public')
    route['spec']['rules'][1]['matches'].insert(3, device_route_patch[0]['value'])
    id_dns = next(obj for obj in expected if obj['kind'] == 'Ingress' and obj['metadata']['name'] == 'stalwart-idp-public-dns')
    assert id_dns['metadata']['annotations']['external-dns.alpha.kubernetes.io/target'] == '2.28.106.230'
    # Runtime authority for this existing CronJob is transferred to the exact
    # Atlantic release; the main-cluster domain cohort must no longer own it.
    expected = [
        obj for obj in expected
        if not (obj['kind'] == 'CronJob' and obj['metadata']['name'] == 'stalwart-tls-reloader')
    ]
    retirement = list(yaml.safe_load_all((ROOT / 'clusters/re8ch/stalwart-main-retirement-patch.yaml').read_text()))
    for patch in retirement:
        obj = next(obj for obj in expected if obj['kind'] == patch['kind'] and
                   obj['metadata']['name'] == patch['metadata']['name'])
        obj['spec'].update(patch['spec'])
    identity = lambda obj: (
        obj['apiVersion'].split('/')[0] if '/' in obj['apiVersion'] else 'core',
        obj['kind'],
        obj['metadata']['namespace'],
        obj['metadata']['name'],
    )
    # The accepted source is grouped for review while the compiler emits a
    # deterministic identity order. Compare the exact objects, not file order.
    assert {identity(obj): obj for obj in target} == {
        identity(obj): obj for obj in expected
    }
    assert stalwart['spec']['replicas'] == 0
    assert 'v1.0.1@sha256:' in stalwart['spec']['template']['spec']['containers'][0]['image']
    assert config['data']['config.json'] == '{"@type":"RocksDb","path":"/var/lib/stalwart/database"}'
    for name in ('stalwart-unified-identity-bootstrap-plan-v2', 'stalwart-userhub-oauth-plan-v1'):
        plan = next(obj for obj in target if obj['kind'] == 'ConfigMap' and obj['metadata']['name'] == name)['data']['plan.ndjson']
        assert '"issuerUrl":"https://db-rw.re8ch.com/auth/v1"' in plan
        assert '"requireAudience":"authenticated"' in plan
        assert '"requireScopes":{"openid":true,"email":true,"profile":true}' in plan
        assert '"name":"re8ch.com"' in plan
        assert '"directoryId":"#re8ch-enterprise-sso"' in plan
    oidc_plans = [
        obj['data']['plan.ndjson']
        for obj in target
        if obj['kind'] == 'ConfigMap' and 'plan.ndjson' in obj.get('data', {})
        and '"object":"Directory"' in obj['data']['plan.ndjson']
    ]
    assert oidc_plans
    assert all('https://auth.re8ch.com' not in plan for plan in oidc_plans)
    assert all('"requireAudience":"stalwart-webui"' not in plan for plan in oidc_plans)
    provisioner = next(
        obj for obj in target
        if obj['kind'] == 'CronJob' and obj['metadata']['name'] == 'stalwart-mailbox-provisioner'
    )
    pod = provisioner['spec']['jobTemplate']['spec']['template']['spec']
    command = next(container for container in pod['containers'] if container['name'] == 'provision')['args'][0]
    assert '/plans/plan.ndjson' in command
    assert any(volume['name'] == 'oidc-plan' for volume in pod['volumes'])
    assert len(target) == 52
    assert not {'Secret', 'Role', 'RoleBinding', 'Job'} & {obj['kind'] for obj in target}
    contract = yaml.safe_load((ROOT / 'contracts/agent-runtime-domain-mail-system.yaml').read_text())['spec']
    assert contract['authorization']['fieldManager'] == 're8ch-release/identity-access-domain-mail-system'
    assert contract['authorization']['requireExisting'] is True
    assert contract['authorization']['forceConflictObjects'] == [
        'apps/Deployment/mail-system/stalwart-webmail',
        'apps/StatefulSet/mail-system/stalwart-flk',
        'cert-manager.io/Certificate/mail-system/stalwart-mail-re8ch',
        'cert-manager.io/Certificate/mail-system/stalwart-phonaid-mta-sts',
        'cert-manager.io/Issuer/mail-system/stalwart-phonaid-cloudflare-dns01',
        'core/ConfigMap/mail-system/stalwart-bootstrap-plan',
        'core/ConfigMap/mail-system/stalwart-bot-access-contract',
        'core/ConfigMap/mail-system/stalwart-config',
        'core/ConfigMap/mail-system/stalwart-idp-bootstrap-plan-v6',
        'core/ConfigMap/mail-system/stalwart-metrics-secret-bootstrap',
        'core/ConfigMap/mail-system/stalwart-unified-identity-bootstrap-plan-v2',
        'core/ConfigMap/mail-system/stalwart-userhub-oauth-plan-v1',
            'batch/CronJob/mail-system/stalwart-mailbox-provisioner',
        'core/ServiceAccount/mail-system/stalwart-metrics-secret-bootstrap',
        'gateway.networking.k8s.io/HTTPRoute/mail-system/stalwart-idp-public',
        'gateway.networking.k8s.io/HTTPRoute/mail-system/stalwart-mta-sts-phonaid',
        'gateway.networking.k8s.io/HTTPRoute/mail-system/stalwart-mta-sts-re8ch',
        'gateway.networking.k8s.io/ReferenceGrant/mail-system/stalwart-phonaid-mta-sts-certificate',
        'operator.victoriametrics.com/VMServiceScrape/mail-system/stalwart-mail',
    ]
    assert contract['lifecycle']['prune'] is False


def test_mail_security_profile_and_transport_resources_are_release_owned():
    documents = list(yaml.safe_load_all(
        (ROOT / 'releases/agent-runtime-domain-mail-system/resources.yaml').read_text()
    ))
    by_key = {
        (obj['kind'], obj['metadata']['name']): obj
        for obj in documents
    }
    plan = by_key[('ConfigMap', 'stalwart-bootstrap-plan')]['data']['plan.ndjson']
    assert '"object":"NetworkListener"' in plan
    assert '"tlsImplicit"' not in plan
    assert '"arcVerify":{"else":"relaxed"}' in plan
    assert '"object":"SpamSettings"' in plan
    assert '"enable":true' in plan
    assert '"scoreSpam":5.0' in plan
    assert '"scoreReject":15.0' in plan
    assert '"scoreDiscard":0.0' in plan
    assert '"mode":"testing"' in plan
    assert '"tlsRpt":true' in plan
    assert '"metricsPolicy":"exclude"' in plan

    stalwart = by_key[('StatefulSet', 'stalwart-flk')]
    container = stalwart['spec']['template']['spec']['containers'][0]
    assert 'v1.0.1@sha256:' in container['image']
    metrics_mount = next(mount for mount in container['volumeMounts']
                         if mount['name'] == 'metrics-auth')
    assert metrics_mount['mountPath'] == '/var/run/stalwart-secrets/metrics'
    assert metrics_mount['readOnly'] is True
    assert next(volume for volume in stalwart['spec']['template']['spec']['volumes']
                if volume['name'] == 'metrics-auth')['secret']['secretName'] == 'stalwart-metrics-auth'

    for key in (
        ('Certificate', 'stalwart-phonaid-mta-sts'),
        ('Issuer', 'stalwart-phonaid-cloudflare-dns01'),
        ('HTTPRoute', 'stalwart-mta-sts-phonaid'),
        ('HTTPRoute', 'stalwart-mta-sts-re8ch'),
        ('ReferenceGrant', 'stalwart-phonaid-mta-sts-certificate'),
        ('VMServiceScrape', 'stalwart-mail'),
    ):
        assert key in by_key


def test_collaboration_contract_uses_provider_discovery_without_new_authority():
    documents = list(yaml.safe_load_all((ROOT / 'releases/agent-runtime-domain-mail-system/resources.yaml').read_text()))
    data = next(obj['data'] for obj in documents if obj['kind'] == 'ConfigMap' and obj['metadata']['name'] == 'stalwart-bot-access-contract')
    assert data['caldav'] == data['baseUrl'] + '/.well-known/caldav'
    assert data['carddav'] == data['baseUrl'] + '/.well-known/carddav'
    assert data['webdav'] == data['baseUrl'] + '/dav/file/{account}'
    assert all('email-local-part' not in value for value in data.values())
    assert 'cross-origin' in data['discoveryContract']
    # This patch is an existing ConfigMap contract correction, not a new
    # workload, token, credential provisioning mechanism or public listener.
    patch = yaml.safe_load((ROOT / 'clusters/re8ch/stalwart-client-discovery-patch.yaml').read_text())
    assert set(patch) == {'apiVersion', 'kind', 'metadata', 'data'}
    assert patch['kind'] == 'ConfigMap'
    assert set(patch['data']) == {'caldav', 'carddav', 'webdav', 'accountContract', 'discoveryContract'}
