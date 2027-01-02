import importlib.util
from pathlib import Path

import pytest

SOURCE = Path(__file__).resolve().parents[1] / 'runtime/code-lookup'


def module():
    spec = importlib.util.spec_from_file_location('code_lookup_revision', SOURCE / 'revision.py')
    value = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(value)
    return value


def test_the_catalog_document_matches_what_the_catalog_accepts():
    value = module().revision('https://code.service.re8ch.com')
    assert value['allowedScopes'] == ['code.read'] and value['openapi']['servers'] == [{'url': value['providerAudience']}]
    assert set(value['openapi']['paths']) == {'/v1/find-symbol', '/v1/find-references', '/v1/list-symbols'}
    for path, methods in value['openapi']['paths'].items():
        operation, = methods.values()
        schema = operation['requestBody']['content']['application/json']['schema']
        assert list(methods) == ['post'] and operation['x-re8ch-scopes'] == ['code.read']
        assert schema['type'] == 'object' and schema['additionalProperties'] is False
        assert set(schema['required']) <= set(schema['properties'])
        assert operation['operationId'] == path.rsplit('/', 1)[1].replace('-', '_')
        assert f"'{path.rsplit('/', 1)[1]}': " in (SOURCE / 'server.py').read_text()


def test_only_a_service_origin_is_accepted():
    for origin in ('http://code.service.re8ch.com', 'https://example.com', 'https://code.service.re8ch.com/x'):
        with pytest.raises(ValueError):
            module().revision(origin)
