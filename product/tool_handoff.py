"""Run with operator-supplied authenticated AgentTown session adapters."""
import secrets
import time


def require(ok, step):
    if not ok:
        raise RuntimeError(step)


def handoff(publisher, reviewer, consumer, fixture, timeout=5):
    """Each adapter verifies identity and returns normalized, redacted MCP results."""
    require(0 < timeout <= 5, 'invalid deadline')
    identities = [s.identity() for s in (publisher, reviewer, consumer)]
    for key in ('subject', 'session'):
        require(all(r.get(key) for r in identities) and
                len({r[key] for r in identities}) == 3, 'independent identities')
    require(len({r['organization'] for r in identities}) == 1 and
            identities[0]['organization'], 'organization')
    require(identities[0]['agent'] == 'town-test-courier' and
            identities[1]['agent'] == 'town-test-host' and
            identities[2]['agent'] == 'town-test-scout', 'agent bindings')
    name = 'hc_echo_' + secrets.token_hex(10)
    require(name not in consumer.tools(), 'baseline')
    # The fixture provides an approved nonce echo upstream and run-scoped
    # revision inputs. It alone maps normalized receipts to product schemas.
    run = fixture(name)
    require(run.name == name, 'fixture')
    def action(actor, verb):
        expected = identities[0] if actor is publisher else identities[1]
        require(actor.identity() == expected, 'actor changed')
        result = actor.call('bifurcate_catalog_action',
                            {'action': verb, 'input': run.payload(verb)})
        require(run.accept(verb, result), verb)

    def visible(expected, start):
        while True:
            found = name in consumer.tools()
            elapsed = time.monotonic() - start
            require(elapsed <= timeout, 'projection deadline')
            if found == expected:
                return round(elapsed * 1000, 3)
            require(elapsed < timeout, 'projection deadline')
            time.sleep(min(0.1, timeout - elapsed))

    def reject_cached():
        require(consumer.identity() == identities[2], 'consumer changed')
        # Call the cached name directly. Never infer denial from tools/list.
        try:
            consumer.call(name, {'nonce': secrets.token_hex(24)})
        except InvocationDenied:
            return
        raise RuntimeError('cached invocation still accepted')

    single = getattr(run, 'single_step', False)
    activated = False
    try:
        if single:
            action(publisher, 'register')
            action(publisher, 'validate')
        else:
            action(publisher, 'submit')
            action(publisher, 'request')
            action(reviewer, 'validate')
        for verb in ('approve', 'publish', 'activate'):
            action(reviewer, verb)
        activated = True
        discovery_ms = visible(True, time.monotonic())
        require(consumer.identity() == identities[2], 'consumer changed')
        challenge = secrets.token_hex(24)
        result = consumer.call(name, {'nonce': challenge})
        require(result.get('nonce') == challenge and
                result.get('revision') == run.revision, 'fresh invocation')
    finally:
        # Adapter verifies run ownership and reconciles ambiguous outcomes.
        if run.withdrawable():
            action(reviewer, 'withdraw')
            withdrawn = time.monotonic()
            if activated:
                reject_cached()
            removal_ms = visible(False, withdrawn)
            if activated:
                reject_cached()
        else:
            require(not activated, 'withdrawal unavailable')
        require(consumer.identity() == identities[2], 'consumer changed')
        if single and run.ref:
            action(publisher, 'status')
        require(run.cleaned(), 'cleanup')
    return {'discovered': True, 'called': True, 'revoked': True,
            'discovery_ms': discovery_ms, 'removal_ms': removal_ms}


class InvocationDenied(Exception):
    """Only an authenticated server denial of this exact withdrawn tool."""
