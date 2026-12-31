"""GitHub bot account IDs are distinct from installation and App IDs."""

# Immutable GitHub actor IDs, verified from /users/<slug>[bot].
AGENT_BOTS = {
    'aurora': 368899288, 'eclipse': 368899326, 'magnetar': 368899328,
    'nebula': 368899331, 'pulsar': 368608246, 'quasar': 368899334,
    'redshift': 368608369, 'solaris': 368899376, 'supernova': 368899378,
    'zenith': 368899384,
}
APP_IDS = {'zenith': 6208614, 'solaris': 6208612, 'aurora': 6208601, 'eclipse': 6208605, 'magnetar': 6208606, 'nebula': 6208607,
           'pulsar': 6197629, 'redshift': 6197635, 'quasar': 6208608, 'supernova': 6208613}
WORKERS = tuple(APP_IDS)
REFS = tuple('centurion-' + name for name in WORKERS)


def evidence_peer(agent, record):
    """Old deferrals use the paired worker. An explicit empty choice opts out."""
    if 'evidencePeer' not in record:
        return peer_for(agent)
    target = record['evidencePeer']
    if target in WORKERS and target != agent:
        return target
    return None


def peer_for(agent):
    # During rolling updates only members of the same deployed cohort can verify one another.
    return WORKERS[WORKERS.index(agent) ^ 1]


ACTIONS = ('github-actions[bot]', 41898282)


def account(agent):
    return agent + '-of-8i[bot]', AGENT_BOTS[agent]


def matches(user, pair):
    return (isinstance(user, dict) and user.get('type') == 'Bot'
            and type(user.get('id')) is int and (user.get('login'), user['id']) == pair)


def worker(user, agent):
    return agent in WORKERS and matches(user, account(agent))


def event_actor(user):
    return any(worker(user, agent) for agent in WORKERS)


def app_id(user):
    return next((APP_IDS[a] for a in WORKERS if worker(user, a)), None)
