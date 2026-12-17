"""Compare registered bot badges to the same SVGs served by the directory."""
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import time
from urllib.request import urlopen

ROOT = Path(__file__).resolve().parents[2]


def agents(catalog):
    if catalog["app_owner"] != "8iops":
        raise ValueError("unexpected App owner")
    for slug, app in catalog["apps"].items():
        if slug in {"8i-agent", "8i-installer"} or app.get("benchmark"):
            continue
        if not re.fullmatch(r"[a-z0-9][a-z0-9-]*-of-8i", slug) or type(app["id"]) is not int:
            raise ValueError("invalid App registration")
        yield slug, app["id"]


def matches(slug, aid, png):
    from PIL import Image, ImageChops, ImageStat
    with urlopen("https://api.github.com/apps/" + slug, timeout=20) as response:
        app = json.load(response)
    if (app["owner"]["login"], app["id"], app["slug"]) != ("8iops", aid, slug):
        raise ValueError("App ownership or ID changed")
    with urlopen(f"https://avatars.githubusercontent.com/in/{aid}?size=200&v=4", timeout=20) as response:
        actual = Image.open(response).convert("RGB")
    with Image.open(png) as expected:
        diff = ImageChops.difference(expected.convert("RGB").resize((64, 64)), actual.resize((64, 64)))
    error = max(ImageStat.Stat(diff).mean)
    print(slug, "mean absolute channel error", round(error, 2), flush=True)
    return error < 6


def upload(slug, png):
    from playwright.sync_api import sync_playwright
    url = "https://github.com/organizations/8iops/settings/apps/" + slug
    with sync_playwright() as playwright:
        ctx = playwright.chromium.launch_persistent_context(str(Path.home() / ".eighti-avatar-profile"))
        try:
            page = ctx.new_page()
            page.goto(url)
            if page.url != url or page.get_by_role("heading", name="Confirm access").count():
                raise RuntimeError("Cloud App manager needs GitHub authentication")
            with page.expect_file_chooser() as chooser:
                page.get_by_role("button", name="Upload a logo...").click()
            chooser.value.set_files(str(png))
            page.get_by_role("button", name="Set new avatar").click()
            page.get_by_text("Your avatar has been updated", exact=False).wait_for(timeout=60000)
        finally:
            ctx.close()


def main(repair):
    catalog = json.loads(Path(__file__).with_name("catalog.json").read_text())
    drift = []
    with tempfile.TemporaryDirectory() as tmp:
        for slug, aid in agents(catalog):
            svg = Path(tmp) / "app.svg"
            png = svg.with_suffix(".png")
            subprocess.run(["go", "run", "./cmd/portrait", slug], cwd=ROOT / "runtime/8i",
                           stdout=svg.open("wb"), check=True)
            subprocess.run(["rsvg-convert", "-o", str(png), str(svg)], check=True)
            if matches(slug, aid, png):
                continue
            if repair:
                upload(slug, png)
                for _ in range(8):
                    time.sleep(15)
                    if matches(slug, aid, png):
                        break
                else:
                    drift.append(slug)
            else:
                drift.append(slug)
    if "GITHUB_OUTPUT" in os.environ:
        with open(os.environ["GITHUB_OUTPUT"], "a") as out:
            print("drift=" + str(bool(drift)).lower(), file=out)
    if drift:
        print("Pending badges:", ", ".join(drift))
        if repair or os.getenv("BROWSER_ENABLED") != "enabled":
            raise SystemExit("Badge mismatch remains. Check cloud browser enrollment and CDN propagation.")


if __name__ == "__main__":
    main(sys.argv[1:] == ["--repair"])
