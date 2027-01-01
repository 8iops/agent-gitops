"""A single Python layer on the reviewed, attested Linux amd64 runtime.

Use a full build for other inputs, removals or incompatible layout. The complete
build remains the default and never consumes these constants.
"""
import ast
import gzip
import hashlib
import io
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import tarfile

REPO = "8iops/agent-gitops"
IMAGE = "ghcr.io/8iops/agent-town-runtime"
PARENT = "sha256:7704ea497e1ac42f2d87f09a1c437c476af8fa05b8c289ee5e536128dec4d745"
SOURCE = "63eb0918bbffc611213801d9268560297b0a9d3c"
RECIPE = "32903b6bdf983691f13c74e37408742664b6a8a9c18d5e241455345b780b1a6e"
ROOT = "runtime/agent-town/"
DOCKERFILE = ROOT + "Dockerfile"
WORKFLOW = ".github/workflows/agent-town-runtime-release.yml"
PYTHON = r"runtime/agent-town/(?:native/)?[a-z][a-z0-9_]*\.py"
APPS = "product/github_apps/"
STATIC_INPUTS = (
    "product/github_apps/centurion.py", "product/github_apps/hosted.py",
    "product/github_apps/installer.py", "product/github_apps/inspect_consumer.py",
    "product/github_apps/catalog.json", ".dockerignore", ".gitattributes",
)


def check(ok, reason):
    if not ok:
        raise ValueError(reason + "; use a full build")


def sha(data):
    return "sha256:" + hashlib.sha256(data).hexdigest()


def run(*args):
    return subprocess.check_output(args)


def inputs(revision):
    recipe = run("git", "show", revision + ":" + DOCKERFILE).decode()
    extra = re.findall(r"product/github_apps/[a-z][a-z0-9_]*\.py", recipe)
    tree = run("git", "ls-tree", "-rz", revision, "--", ROOT, *STATIC_INPUTS, *extra)
    result = {}
    for line in tree.decode().split("\0"):
        if line:
            info, path = line.split("\t", 1)
            mode, kind, oid = info.split()
            check(kind == "blob" and mode in ("100644", "100755"), "unsupported build input")
            result[path] = (mode, run("git", "cat-file", "blob", oid))
    return result


def layout(files):
    """Keep the validation RUN and all non-Python inputs frozen."""
    lines = files[DOCKERFILE][1].decode().splitlines(keepends=True)
    start = max(i for i, line in enumerate(lines) if line.startswith("RUN ")) + 1
    start = next((i for i,line in enumerate(lines) if line.startswith("COPY " + APPS)), start)
    targets, frozen = {}, lines[:start]
    end = next(i for i, line in enumerate(lines) if i >= start and line.startswith("COPY --from="))
    for line in lines[start:end]:
        if line.startswith("COPY " + APPS):
            parts = line.rstrip("\n").split(" ")
            check(parts[-1] == "/app/" + APPS and len(parts) >= 3, "invalid App destination")
            for source in parts[1:-1]:
                if source == APPS + "catalog.json":
                    frozen.append(line)
                    continue
                target = "app/" + source
                check(re.fullmatch(APPS + r"[a-z][a-z0-9_]*\.py", source)
                      and source in files and files[source][0] == "100644" and target not in targets,
                      "invalid App COPY")
                targets[target] = source
            continue
        if line == "COPY runtime/agent-town/coord_*.py /app/\n":
            frozen.append(line)
            for source in files:
                if source.startswith(ROOT + "coord_") and source.endswith(".py") and "/" not in source[len(ROOT):]:
                    target = "app/" + Path(source).name
                    check(re.fullmatch(PYTHON, source) and files[source][0] == "100644"
                          and target not in targets, "invalid wildcard input")
                    targets[target] = source
            continue
        if not line.startswith("COPY " + ROOT):
            frozen.append(line)
            continue
        parts = line.rstrip("\n").split(" ")
        sources, destination = parts[1:-1], parts[-1]
        if not sources or not all(re.fullmatch(PYTHON, source) for source in sources):
            frozen.append(line)
        else:
            check(destination == "/app/" or (len(sources) == 1 and
                  destination == "/app/" + Path(sources[0]).name), "unreviewed destination")
        for source in sources:
            if not re.fullmatch(PYTHON, source):
                continue
            target = "app/" + Path(source).name
            check(target not in targets and source in files and files[source][0] == "100644",
                  "duplicate, missing or nonregular Python input")
            targets[target] = source
    return targets, frozen + lines[end:]


def relative(blob):
    return {(node.level, node.module) for node in ast.walk(ast.parse(blob))
            if isinstance(node, ast.ImportFrom) and node.level}


def imports(blob, package=None, inherited=frozenset()):
    names = set()
    for node in ast.walk(ast.parse(blob)):
        if isinstance(node, ast.Import):
            names.update(item.name.split(".")[0] for item in node.names)
        elif isinstance(node, ast.ImportFrom):
            if node.level:
                # The parent image already runs this file with the same import.
                check((node.level, node.module) in inherited or package is not None and node.level == 1 and node.module
                      and (not package or APPS + node.module + ".py" in package), "relative import")
                continue
            names.add(node.module.split(".")[0])
    return names


def layer(old, new):
    check(sha(old[DOCKERFILE][1]) == "sha256:" + RECIPE, "parent recipe differs")
    before, frozen = layout(old)
    after, current = layout(new)
    check(frozen == current and old[DOCKERFILE][0] == new[DOCKERFILE][0], "non-Python Dockerfile change")
    check(before.items() <= after.items(), "removed or remapped runtime file")
    changed = {k for k in old.keys() | new.keys() if old.get(k) != new.get(k)} - {DOCKERFILE}
    # No COPY reads the top-level README, so a text change there does not alter the image.
    if "README" not in new[DOCKERFILE][1].decode():
        changed -= {ROOT + "README.md"}
    check(changed and changed <= set(after.values()), "empty delta or build dependency changed")
    check((set(after.values()) - set(before.values())) <= changed, "new COPY of unchanged input")

    known = {Path(name).stem for name in after if name.count("/") == 1} | sys.stdlib_module_names
    known |= {mod for source in before.values() for mod in imports(old[source][1], set() if source.startswith(APPS) else None)}
    output = io.BytesIO()
    with tarfile.open(fileobj=output, mode="w", format=tarfile.USTAR_FORMAT) as tar:
        for target, source in sorted(after.items()):
            if source not in changed:
                continue
            check(target not in {"app/" + Path(k).name for k in old if k not in before.values()},
                  "collision with earlier build input")
            check(Path(source).stem not in sys.stdlib_module_names, "standard library shadow")
            data = new[source][1]
            inherited = relative(old[source][1]) if target in before else frozenset()
            check(imports(data, set(after.values()) if source.startswith(APPS) else None, inherited) <= known,
                  "new Python dependency")
            info = tarfile.TarInfo(target)
            info.size, info.mode = len(data), 0o644
            tar.addfile(info, io.BytesIO(data))
    return output.getvalue(), {p: sha(new[p][1]) for p in sorted(changed)}


def verify(old, new, config, result, payload):
    check(new["layers"][:-1] == old["layers"] and old["mediaType"] == new["mediaType"],
          "registry changed an inherited layer")
    check(config["os"] == result["os"] == "linux" and config["architecture"] == result["architecture"] == "amd64"
          and config["config"] == result["config"], "runtime configuration changed")
    check(config["rootfs"]["type"] == result["rootfs"]["type"] == "layers" and
          result["rootfs"]["diff_ids"] == config["rootfs"]["diff_ids"] + [sha(payload)],
          "unexpected filesystem changes")


def publish(revision, output):
    check(re.fullmatch("[0-9a-f]{40}", revision) and revision == run("git", "rev-parse", "HEAD").decode().strip(),
          "unexpected build revision")
    subprocess.run(["git", "merge-base", "--is-ancestor", SOURCE, revision], check=True)
    parent = IMAGE + "@" + PARENT
    run("gh", "attestation", "verify", "oci://" + parent, "-R", REPO, "--source-digest", SOURCE,
        "--source-ref", "refs/heads/main", "--signer-workflow", REPO + "/" + WORKFLOW,
        "--deny-self-hosted-runners", "--format", "json")
    for commit in (SOURCE, revision):
        check(run("gh", "api", "repos/" + REPO + "/commits/" + commit, "--jq",
                  ".commit.verification.reason").strip() == b"valid", "unverified source commit")
    payload, sources = layer(inputs(SOURCE), inputs(revision))
    (output / "python.tar").write_bytes(payload)
    tag = IMAGE + ":candidate-" + os.environ["GITHUB_RUN_ID"] + "-" + os.environ["GITHUB_RUN_ATTEMPT"]
    run("crane", "append", "-b", parent, "-f", str(output / "python.tar"), "-t", tag)
    digest = run("crane", "digest", tag).decode().strip()
    check(re.fullmatch("sha256:[0-9a-f]{64}", digest), "invalid registry digest")
    child = IMAGE + "@" + digest
    old = json.loads(run("crane", "manifest", parent))
    new = json.loads(run("crane", "manifest", child))
    verify(old, new, json.loads(run("crane", "config", parent)),
           json.loads(run("crane", "config", child)), payload)
    descriptor = new["layers"][-1]
    blob = run("crane", "blob", IMAGE + "@" + descriptor["digest"])
    check(sha(blob) == descriptor["digest"] and len(blob) == descriptor["size"]
          and gzip.decompress(blob) == payload, "uploaded layer differs from source")
    run("crane", "tag", child, revision)
    check(run("crane", "digest", IMAGE + ":" + revision).decode().strip() == digest, "tag differs")
    receipt = dict(parent=parent, parentSource=SOURCE, layer=descriptor, files=sources)
    (output / "python-layer.json").write_text(json.dumps(receipt, sort_keys=True))
    print(digest)


if __name__ == "__main__":
    publish(os.environ["GITHUB_SHA"], Path(os.environ["RUNNER_TEMP"]))
