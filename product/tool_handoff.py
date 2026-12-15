"""Run with operator-supplied authenticated AgentTown session adapters."""
import secrets
import time


def require(ok, step):
    if not ok:
        raise RuntimeError(step)


def handoff(publisher, reviewer, consumer, fixture, timeout=30):
    """Each adapter verifies identity and returns normalized, redacted MCP results."""
    identities = [s.identity() for s in (publisher, reviewer, consumer)]
    for key in ('subject', 'session'):
        require(all(r.get(key) for r in identities) and
                len({r[key] for r in identities}) == 3, 'independent identities')
    require(len({r['organization'] for r in identities}) == 1 and
            identities[0]['organization'], 'organization')
    require(identities[0]['agent'] == 'town-test-courier' and
            identities[2]['agent'] == 'town-test-scout', 'agent bindings')
    name = 'hc_echo_' + secrets.token_hex(10)
    require(name not in consumer.tools(), 'baseline')
    # The fixture provides an approved nonce echo upstream and run-scoped
    # revision inputs. It alone maps normalized receipts to product schemas.
    run = fixture(name)
    require(run.name == name, 'fixture')
    def action(actor, verb):
        result = actor.call('bifurcate_catalog_action',
                            {'action': verb, 'input': run.payload(verb)})
        require(run.accept(verb, result), verb)

    def visible(expected):
        limit = time.monotonic() + timeout
        while (name in consumer.tools()) != expected:
            require(time.monotonic() < limit, 'projection')
            time.sleep(0.25)

    action(publisher, 'submit')
    try:
        action(publisher, 'request')
        for verb in ('validate', 'approve', 'publish', 'activate'):
            action(reviewer, verb)
        visible(True)
        require(consumer.identity() == identities[2], 'consumer changed')
        challenge = secrets.token_hex(24)
        result = consumer.call(name, {'nonce': challenge})
        require(result.get('nonce') == challenge and
                result.get('revision') == run.revision, 'fresh invocation')
    finally:
        # Adapter verifies run ownership and reconciles ambiguous outcomes.
        if run.withdrawable():
            action(reviewer, 'withdraw')
        visible(False)
        require(consumer.denied(name, {'nonce': secrets.token_hex(24)}),
                'cached invocation still accepted')
        require(consumer.identity() == identities[2], 'consumer changed')
        require(run.cleaned(), 'cleanup')
    return {'discovered': True, 'called': True, 'revoked': True}
