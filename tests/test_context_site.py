import json
from pathlib import Path
import re
import sys

ROOT = Path(__file__).parents[1]


def test_cross_org_context_and_pages_are_public_safe():
    context = json.loads((ROOT / "governance/cross-org-context.json").read_text())
    html = (ROOT / "site/index.html").read_text() + (ROOT / "site/install/index.html").read_text()
    assert context["repository"] == "8iops/agent-gitops"
    assert len(context["relatedRepositories"]) >= 3
    for value in ("canonical", "application/ld+json", "https://re8ch.com/", "Observability Wiki"):
        assert value in html
    for value in ("kubectl get", "Secret/data", "10.251.", "223.159."):
        assert value not in html


def test_install_page_lists_every_capability_block():
    capabilities = json.loads((ROOT / "product/capabilities.json").read_text())
    for page in ("site/install/index.html", "site/zh-CN/install/index.html"):
        html = (ROOT / page).read_text()
        for block in capabilities["blocks"]:
            assert f'data-block="{block["id"]}"' in html
    assert "customer-status" in (ROOT / "site/install/index.html").read_text()
    assert (ROOT / "site/llms.txt").read_text().startswith("# 8i")


def test_every_page_has_the_same_frame():
    sys.path.insert(0, str(ROOT / "operations/site"))
    import shell
    pages = [p for p in (ROOT / "site").rglob("index.html") if p.parent.name != "agent-town" and "api" not in p.parts]
    assert len(pages) > 30
    for page in pages:
        html = page.read_text()
        lang = re.search('<html lang="([^"]+)"', html)[1]
        assert f'links="{shell.attribute(shell.links(lang))}"' in html, page
        assert html.count('rel="stylesheet" href="/assets/style.css"') == 1 and "<style" not in html, page


def test_the_install_page_names_the_permissions_of_the_app():
    granted = json.loads((ROOT / "product/github_apps/catalog.json").read_text())["apps"]["8i-agent"]["permissions"]
    assert {k for k, v in granted.items() if v == "write"} == {"issues"}, "the install pages say that only Issues are written"


def test_a_changed_asset_gets_a_new_address(tmp_path):
    import importlib.util
    spec = importlib.util.spec_from_file_location('stamp', Path(__file__).resolve().parents[1] / 'operations/site/stamp.py')
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    (tmp_path / 'assets').mkdir()
    page, style = tmp_path / 'index.html', tmp_path / 'assets/style.css'
    seen = []
    for css in ('a{}', 'b{}'):
        style.write_text(css)
        page.write_text('<link href="/assets/style.css"><script src="/hive/theme.js"></script>')
        module.stamp(tmp_path)
        seen.append(page.read_text())
    assert '/assets/style.css?v=' in seen[0] and '"/hive/theme.js"' in seen[0]
    assert seen[0] != seen[1]
