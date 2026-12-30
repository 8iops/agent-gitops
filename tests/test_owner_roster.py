import json
from pathlib import Path
from product.github_apps import owner_identity as roster


def test_each_agent_has_its_own_registered_app_and_peer():
    apps = json.loads(Path("product/github_apps/catalog.json").read_text())["apps"]
    assert set(roster.WORKERS) == set(roster.AGENT_BOTS)
    assert len(set(roster.APP_IDS.values())) == len(roster.WORKERS)
    for agent in roster.WORKERS:
        assert roster.APP_IDS[agent] == apps[agent + "-of-8i"]["id"]
        peer = roster.peer_for(agent)
        assert peer != agent and roster.peer_for(peer) == agent
