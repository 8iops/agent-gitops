"""The Claude plugin must match the endpoint and tools that the 8i runtime serves."""

import json
from pathlib import Path
import re

ROOT = Path(__file__).resolve().parents[1]
PLUGIN = ROOT / "plugins/8i"
SOURCE = (ROOT / "runtime/8i/plugin_mcp.go").read_text()
TOOLS = set(re.findall(r'pluginTool\(s, "([a-z_]+)"', SOURCE))


def test_plugin_uses_the_released_endpoint():
    servers = json.loads((PLUGIN / ".mcp.json").read_text())["mcpServers"]
    release = (ROOT / "releases/agent-runtime-exact-eighti-runtime/resources.yaml").read_text()
    origin = re.search(r"name: EIGHTI_PUBLIC_ORIGIN\s+value: (\S+)", release)[1]
    path = re.search(r'pluginPath\s+= "([^"]+)"', SOURCE)[1]
    # No header: a credential never ships in the package.
    assert servers == {"8i": {"type": "http", "url": origin + path}}
    assert origin + path in (PLUGIN / "README.md").read_text()


def test_documents_name_exactly_the_served_tools():
    assert len(TOOLS) == 18
    named = lambda text: set(re.findall(r"`([a-z]+(?:_[a-z]+)+)`", text)) - {"activity_not_installed"}
    assert named((PLUGIN / "README.md").read_text()) == TOOLS
    for skill in PLUGIN.glob("skills/*/SKILL.md"):
        assert named(skill.read_text()) <= TOOLS, skill


def test_marketplace_lists_the_plugin():
    market = json.loads((ROOT / ".claude-plugin/marketplace.json").read_text())
    manifest = json.loads((PLUGIN / ".claude-plugin/plugin.json").read_text())
    [entry] = market["plugins"]
    assert entry["name"] == manifest["name"]
    assert (ROOT / entry["source"]).resolve() == PLUGIN
