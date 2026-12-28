"""GitHub bot account IDs are distinct from installation and App IDs."""

# Immutable GitHub actor IDs, verified from /users/<slug>[bot].
AGENT_BOTS = {
    'aurora': 368899288, 'eclipse': 368899326, 'magnetar': 368899328,
    'nebula': 368899331, 'pulsar': 368608246, 'quasar': 368899334,
    'redshift': 368608369, 'solaris': 368899376, 'supernova': 368899378,
    'zenith': 368899384,
}
# Only these two agents currently receive owner orders.
WORKERS = ('zenith', 'solaris')
APP_IDS = {'zenith': 6208614, 'solaris': 6208612}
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
