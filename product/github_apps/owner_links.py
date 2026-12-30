"""Read the current GitHub closing relationship. Mentions do not count."""
import json

SLOT_PREFIX = "8i product slot v1\n"
_QUERY = """query($owner:String!,$name:String!,$number:Int!){
  repository(owner:$owner,name:$name){
    ref(qualifiedName:"refs/heads/8i-multi-slot"){target{... on Commit{message}}}
    issue(number:$number){url state closedByPullRequestsReferences(first:1){totalCount}}
  }
}"""


def inactive(api, repository, state):
    number = state["issue"]
    owner, name = repository.split("/")
    variables = dict(owner=owner, name=name, number=number)
    reply = api("POST", "/graphql", dict(query=_QUERY, variables=variables))
    if reply.get("errors"):
        raise ValueError("cannot verify issue coverage")
    item = reply["data"]["repository"]["issue"]
    if (not item or item["url"] != f"https://github.com/{repository}/issues/{number}"
            or item["state"] not in ("OPEN", "CLOSED")):
        raise ValueError("unexpected issue identity")
    count = item["closedByPullRequestsReferences"]["totalCount"]
    if type(count) is not int or count < 0:
        raise ValueError("unexpected closing PR count")
    if item["state"] == "CLOSED" or count:
        return True
    # A PR may later be unlinked. Never revive a claim after its slot moved.
    message = reply["data"]["repository"]["ref"]["target"]["message"]
    if not message.startswith(SLOT_PREFIX):
        raise ValueError("unexpected slot record")
    slot = json.loads(message[len(SLOT_PREFIX):])
    return slot["issue"] != number or slot["fence"] != state["fence"]


def branch_name(value):
    """Accept a GitHub-sourced branch only, never an issue or model field."""
    if (not isinstance(value, str) or value in ('', '@') or value.startswith('-')
            or any(c.isspace() or not c.isprintable() or c in '~^:?*[\\' for c in value)
            or '..' in value or '@{' in value or value.endswith('.')
            or any(not part or part.startswith('.') or part.endswith('.lock') for part in value.split('/'))):
        raise ValueError('invalid default branch')
    return value


def branch_param(value):
    from urllib.parse import quote
    return quote(branch_name(value), safe='')


def session_branch(api):
    # Legacy trusted transports only supported main; the new broker sets this
    # once per repository session from installation metadata.
    return branch_name(vars(api).get('default_branch', 'main'))
