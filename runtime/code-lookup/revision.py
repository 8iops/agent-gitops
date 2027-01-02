"""Print the Catalog revision document for one service origin: python3 revision.py https://NAME.service.re8ch.com"""
import json
import re
import sys

SCOPE = 'code.read'
TOOL = 'tool://8iops/code-lookup'
REPOSITORIES = ['8iops/agent-gitops', 're8ch/service-backend']
TEXT = {'type': 'string', 'minLength': 1}
REPOSITORY = {'type': 'string', 'enum': REPOSITORIES}
NAME = TEXT | {'maxLength': 256, 'description': 'Symbol name, or Class/method for a member'}
FILE = TEXT | {'maxLength': 512, 'description': 'File path inside the repository'}
OPERATIONS = {
    'find-symbol': ('Find where a Python or Go symbol is defined on the default branch. The answer names its commit.',
                    {'repository': REPOSITORY, 'name': NAME,
                     'path': FILE | {'description': 'Optional file or directory to search in'},
                     'include_body': {'type': 'boolean', 'description': 'Also return the source of each match'},
                     'substring': {'type': 'boolean', 'description': 'Match part of the last name'}},
                    ['repository', 'name']),
    'find-references': ('Find the code that uses a Python or Go symbol. Take name and path from find_symbol.',
                        {'repository': REPOSITORY, 'name': NAME, 'path': FILE}, ['repository', 'name', 'path']),
    'list-symbols': ('List the top-level symbols of one Python or Go file.',
                     {'repository': REPOSITORY, 'path': FILE}, ['repository', 'path']),
}


def revision(origin):
    if not re.fullmatch(r'https://[a-z0-9][a-z0-9-]*\.service\.re8ch\.com', origin):
        raise ValueError('invalid service origin')
    paths = {}
    for name, (summary, properties, required) in OPERATIONS.items():
        schema = {'type': 'object', 'properties': properties, 'required': required, 'additionalProperties': False}
        paths['/v1/' + name] = {'post': {
            'operationId': name.replace('-', '_'), 'summary': summary, 'x-re8ch-scopes': [SCOPE],
            'requestBody': {'required': True, 'content': {'application/json': {'schema': schema}}},
            'responses': {'200': {'description': 'Matches, or a correctable error',
                                  'content': {'application/json': {'schema': {'type': 'object'}}}}}}}
    return {'toolRef': TOOL, 'providerAudience': origin, 'allowedScopes': [SCOPE],
            'openapi': {'openapi': '3.1.0', 'servers': [{'url': origin}], 'info': {'title': 'Code lookup', 'version': '1'},
                        'security': [{'bearerAuth': []}],
                        'components': {'securitySchemes': {'bearerAuth': {'type': 'http', 'scheme': 'bearer'}}},
                        'paths': paths}}


if __name__ == '__main__':
    print(json.dumps(revision(sys.argv[1]), sort_keys=True))
