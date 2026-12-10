#!/usr/bin/env python3
"""Pure explicit module selection. No credentials, Kubernetes client or executor."""
import argparse
import copy
import json
from pathlib import Path
from urllib.parse import urlsplit

import jsonschema

ROOT = Path(__file__).resolve().parents[2]
CATALOG_ROOT = ROOT / 'modules/8i/components'

def _load(name):
    return json.loads((CATALOG_ROOT / name).read_text())


def _unique(items, key, label):
    values = [item[key] for item in items]
    if len(values) != len(set(values)):
        raise ValueError('duplicate ' + label)


def resolve(selection, installed=None):
    """Return a non-executable selection plan; never expand implicit dependencies."""
    selection = copy.deepcopy(selection)
    jsonschema.validate(selection, _load('selection.schema.json'))
    catalog = _load('catalog.json')
    jsonschema.validate(catalog, _load('catalog.schema.json'))
    _unique(catalog['components'], 'id', 'catalog component')
    components = {row['id']: row for row in catalog['components']}
    _unique(selection['components'], 'component', 'component selection')
    choices = {row['component']: row for row in selection['components']}
    preset = selection.get('preset')
    if preset and not set(catalog['presets'][preset]['components']).issubset(choices):
        raise ValueError('preset requires every component mode to be explicit')
    previous = []
    if installed is not None:
        installed = copy.deepcopy(installed)
        jsonschema.validate(installed, _load('installed.schema.json'))
        if installed['customerId'] != selection['customerId']:
            raise ValueError('installed records belong to another customer')
        previous = installed['modules']
        _unique(previous, 'component', 'installed module component')
        managed = [row for row in previous if row['mode'] == 'managed']
        for key in ['installationId', 'recordName', 'leaseName']:
            _unique(managed, key, 'installed module ' + key)
    modules = []
    for choice in selection['components']:
        component = choice['component']
        mode = choice['mode']
        if mode == 'disabled':
            continue
        definition = components[component]
        row = {'component': component, 'label': definition['label'],
               'family': definition['family'], 'mode': mode,
               'installable': False, 'executionAllowed': False,
               'inventory': [], 'permissionRequests': []}
        if mode == 'external':
            endpoint = choice['externalRef']['endpoint']
            try:
                uri = urlsplit(endpoint)
                port = uri.port
            except ValueError:
                raise ValueError('external endpoint is invalid') from None
            if (uri.scheme != 'https' or not uri.hostname or uri.username is not None
                    or uri.password is not None or uri.query or uri.fragment
                    or any(ord(c) < 33 for c in endpoint) or '\\' in endpoint):
                raise ValueError('external reference must be a credential-free HTTPS endpoint')
            if port == 0:
                raise ValueError('external endpoint port is invalid')
            row.update(status='external-reference-only', externalRef=choice['externalRef'])
        else:
            # No module adapter has yet been independently qualified. Existing
            # core D/S installation remains a separate, unchanged protocol.
            module_id = selection['installationId'] + '-' + component
            row.update(status='not-installable', reason='qualified module recipe unavailable',
                       installationId=module_id, recordName='eighti-install-' + module_id,
                       leaseName='eighti-lease-' + module_id, targetBindingRequired=True)
        modules.append(row)
    candidates = []
    for old in previous:
        if old['mode'] == 'external':
            if choices.get(old['component'], {}).get('mode') == 'managed':
                raise ValueError('external module requires separately reviewed adoption')
            continue
        if choices.get(old['component'], {}).get('mode') != 'managed':
            candidates.append({'component': old['component'], 'installedRecord': old,
                               'action': 'review-retained-revoke', 'dataDisposition': 'retain',
                               'requiresSeparateApproval': True, 'executionAllowed': False})
        else:
            desired = next(x for x in modules if x['component'] == old['component'])
            if any(desired[key] != old[key] for key in ['installationId', 'recordName', 'leaseName']):
                raise ValueError('module identity change requires a separate reviewed migration')
    return {'schemaVersion': 1, 'customerId': selection['customerId'],
            'installationId': selection['installationId'], 'preset': preset,
            'requestedComponents': selection['components'],
            'modules': modules, 'retainedRevokeCandidates': candidates,
            'inventory': [], 'permissionRequests': [], 'prune': False,
            'executionAllowed': False, 'installedStateInferred': False,
            'coreInstallationIncluded': False}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('selection', type=Path)
    parser.add_argument('--installed', type=Path)
    parser.add_argument('--output', type=Path)
    args = parser.parse_args()
    try:
        result = resolve(json.loads(args.selection.read_text()),
                         json.loads(args.installed.read_text()) if args.installed else None)
    except (OSError, ValueError, jsonschema.ValidationError):
        raise SystemExit('component selection input rejected; private input suppressed') from None
    data = json.dumps(result, indent=2) + '\n'
    if args.output:
        # Plans may contain private prior resource identities. Never overwrite
        # an existing receipt and never make it group/world readable.
        import os
        try:
            fd = os.open(args.output, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
            with os.fdopen(fd, 'w') as stream:
                stream.write(data)
        except OSError:
            raise SystemExit('selection output unavailable; existing receipt is never overwritten') from None
    else:
        print(data, end='')


if __name__ == '__main__':
    main()
