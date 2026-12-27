"""Read-only 8i portfolio census. Only aggregate counts leave the local state directory."""
import argparse
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
import fcntl
import hashlib
import json
import os
from pathlib import Path
import re
import stat
import socket
import subprocess
import tempfile
import time

BROKER = "/usr/bin/8i-github"
SLUG = re.compile(r"[A-Za-z0-9-]+/[A-Za-z0-9_.-]+")
LINKS = """closedByPullRequestsReferences(first:50,includeClosedPrs:true) {
  totalCount nodes {id state} }"""
QUERY = """query($org:String!,$repo:String!,$i:String,$d:String,$issues:Boolean!,$discussions:Boolean!){
 repository(owner:$org,name:$repo){
  databaseId nameWithOwner isArchived
  issues(first:50,states:[OPEN],after:$i) @include(if:$issues){
   totalCount pageInfo {hasNextPage endCursor}
   nodes {number updatedAt comments {totalCount} %s}
  }
  discussions(first:50,states:[OPEN],after:$d) @include(if:$discussions){
   totalCount pageInfo {hasNextPage endCursor}
   nodes {number updatedAt comments {totalCount} answer {id}}
  }
 }
}""" % LINKS
CHANNELS = ("issues", "discussions")
CATEGORIES = ("merged_pending_acceptance", "pending_review", "discussion_pool",
              "unanswered", "no_reference", "closed_unmerged")


def require(condition):
    if not condition:
        raise ValueError("invalid or incomplete evidence")


def fingerprint(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True).encode()).hexdigest()


def count(value):
    require(type(value) is int and value >= 0)
    return value


def call(*args, payload=None):
    # No inherited GitHub credentials. The wrapper supplies a repository-scoped token.
    env = {k: v for k, v in os.environ.items() if k.lower() in
           ("https_proxy", "no_proxy", "ssl_cert_file", "ssl_cert_dir")}
    env.update(GH_PROMPT_DISABLED="1", GH_NO_UPDATE_NOTIFIER="1", PATH="/usr/bin:/bin")
    with tempfile.TemporaryDirectory() as home:
        env["HOME"] = home
        result = subprocess.run([BROKER, *args], env=env, timeout=270 if args == ("list",) else 120,
                                input=json.dumps(payload).encode() if payload else b"",
                                stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, check=True)
    return json.loads(result.stdout)


def inventory():
    rows = call("list")
    require(isinstance(rows, list) and rows)
    repos = {}
    for row in rows:
        slug = row["repository"]
        require(SLUG.fullmatch(slug) and slug.split("/")[1] not in (".", ".."))
        grants = row["permissions"]
        readable = all(grants.get(k) in ("read", "write")
                       for k in ("issues", "pull_requests", "discussions"))
        key = slug.lower()
        require(key not in repos or repos[key][1] == readable)
        repos[key] = (slug, readable)
    return sorted(repos.values())


def classify(channel, item):
    require(count(item["number"]) > 0)
    updated = item["updatedAt"]
    require(datetime.fromisoformat(updated.replace("Z", "+00:00")).tzinfo)
    replies = count(item["comments"]["totalCount"])
    tags = []
    evidence = []
    if channel == "discussions":
        tags.append("discussion_pool")
        if not replies and item["answer"] is None:
            tags.append("unanswered")
    else:
        refs = item["closedByPullRequestsReferences"]
        # Never infer no references from a partial list or inaccessible nodes.
        links = {p["id"]: p["state"] for p in refs["nodes"]}
        require(len(links) == count(refs["totalCount"]))
        states = set(links.values())
        require(states <= {"MERGED", "OPEN", "CLOSED"})
        evidence = sorted(links.items())
        if "MERGED" in states:
            tags.append("merged_pending_acceptance")
        if "OPEN" in states:
            tags.append("pending_review")
        if not tags:
            tags.append("closed_unmerged" if states else "no_reference")
    return dict(tags=tags, updated=updated, digest=fingerprint([tags, updated, replies, evidence]))


def fetch(slug):
    require(SLUG.fullmatch(slug))
    org, repo = slug.split("/")
    variables = dict(org=org, repo=repo, i=None, d=None, issues=True, discussions=True)
    seen = set()
    totals = {}
    records = {}
    identity = None
    for _ in range(100):
        response = call(slug, "gh", "api", "graphql", "--input", "-",
                        payload=dict(query=QUERY, variables=variables.copy()))
        require(not response.get("errors"))
        obj = response["data"]["repository"]
        require(obj["nameWithOwner"].lower() == slug.lower())
        current = (count(obj["databaseId"]), obj["isArchived"])
        require(current[0] and type(current[1]) is bool and identity in (None, current))
        identity = current
        for channel in CHANNELS:
            if not variables[channel]:
                continue
            page = obj[channel]
            total = count(page["totalCount"])
            require(totals.setdefault(channel, total) == total)
            for item in page["nodes"]:
                value = classify(channel, item)
                key = channel + "/" + str(item["number"])
                require(records.setdefault(key, value) == value)
            info = page["pageInfo"]
            more = info["hasNextPage"]
            require(type(more) is bool)
            variables[channel] = more
            if more:
                cursor = info["endCursor"]
                require(isinstance(cursor, str) and cursor and (channel, cursor) not in seen)
                seen.add((channel, cursor))
                variables[channel[0]] = cursor
            else:
                require(sum(k.startswith(channel + "/") for k in records) == total)
        if not any(variables[c] for c in CHANNELS):
            return dict(id=identity[0], archived=identity[1], records=records)
    raise ValueError("page budget exceeded")


def delta(before, after):
    a, b = set(before), set(after)
    return dict(added=sorted(b-a), no_longer_open=sorted(a-b),
                changed=sorted(k for k in a & b if before[k] != after[k]))


def read_one(pair):
    slug, granted = pair
    if not granted:
        return None, "insufficient_permissions"
    try:
        return fetch(slug), None
    except subprocess.TimeoutExpired:
        return None, "timeout"
    except (OSError, subprocess.CalledProcessError):
        return None, "broker_or_api"
    except (KeyError, AttributeError, TypeError, ValueError, OverflowError):
        return None, "incomplete_evidence"


def reconcile(previous, stamp, minimum):
    rows = previous.get("repos", {})
    try:
        names = inventory()
    except (OSError, subprocess.SubprocessError, KeyError, TypeError, AttributeError, ValueError):
        names = []
    current = {}
    by_id = {row["id"]: row for row in rows.values() if row.get("id")}
    seen_ids = set()
    pending = []
    for pair in names:
        key = fingerprint(pair[0].lower())
        old = rows.get(key, {})
        if pair[1] and old.get("status") == "ok" and old.get("verified_at", "")[:10] == stamp[:10]:
            current[key] = old
            seen_ids.add(old["id"])
        else:
            pending.append(pair)
    with ThreadPoolExecutor(max_workers=2) as pool:
        for (slug, _), (snapshot, failure) in zip(pending, pool.map(read_one, pending)):
            key = fingerprint(slug.lower())
            old = rows.get(key, {})
            if snapshot and (snapshot["id"] in seen_ids or old.get("id", snapshot["id"]) != snapshot["id"]):
                failure = "identity_mismatch"
            if failure:
                current[key] = dict(old, attempted_at=stamp, status=failure, changes=None)
                continue
            sid = snapshot["id"]
            seen_ids.add(sid)
            baseline = by_id.get(sid)
            changes = delta(baseline["records"], snapshot["records"]) if baseline else None
            current[key] = dict(snapshot, verified_at=stamp, attempted_at=stamp, status="ok", changes=changes)
    for key, old in rows.items():
        if key not in current and old.get("id") not in seen_ids:
            current[key] = dict(old, attempted_at=stamp, changes=None, status="not_listed" if names else "inventory_failed")
    return dict(schema=1, observed_at=stamp, listed=len(names), inventory_ok=len(names) >= minimum,
                repos=current)


def summary(state):
    stats, tags, changes = Counter(), Counter(), Counter()
    for row in state["repos"].values():
        stats[row["status"]] += 1
        if row["status"] != "ok":
            continue
        stats["archived"] += int(row["archived"])
        stats["items"] += len(row["records"])
        for item in row["records"].values():
            tags.update(item["tags"])
        for key, items in (row["changes"] or {}).items():
            changes[key] += len(items)
    return dict(observed_at=state["observed_at"], listed=state["listed"],
                complete=state["inventory_ok"] and stats["ok"] == len(state["repos"]),
                stats=dict(stats), categories={k: tags[k] for k in CATEGORIES}, changes=dict(changes))


def save(path, data):
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False, mode="w") as out:
        json.dump(data, out, sort_keys=True)
        out.flush()
        os.fsync(out.fileno())
    os.replace(out.name, path)


def private_directory(root):
    root.mkdir(mode=0o700, exist_ok=True)
    st = root.lstat()
    require(stat.S_ISDIR(st.st_mode) and st.st_uid == os.getuid() and not st.st_mode & 0o077)


def run(root, minimum):
    require(minimum > 0)
    private_directory(root)
    path = root / "current.json"
    with (root / "scan.lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        previous = json.loads(path.read_bytes()) if path.exists() else {"schema": 1}
        require(previous["schema"] == 1)
        stamp = datetime.now(timezone.utc).isoformat(timespec="seconds")
        state = reconcile(previous, stamp, minimum)
        report = summary(state)
        save(path, state)
    return report


STATE = Path("/var/lib/8i-scan/state")
RETRY = 900


def tick(root, now):
    """Run on first start and each UTC date. A crash consumes an attempt."""
    day = now.date()
    tomorrow = datetime.combine(day + timedelta(days=1), datetime.min.time(), timezone.utc)
    path = root / "schedule.json"
    entry = json.loads(path.read_bytes()) if path.exists() else {}
    if entry and entry["day"] >= day.isoformat():
        if entry["day"] != day.isoformat() or entry["done"] or entry["attempt"] >= 2:
            return tomorrow
        retry_at = datetime.fromisoformat(entry["retry_at"])
        if now < retry_at:
            return min(tomorrow, retry_at)
    else:
        entry = dict(day=day.isoformat(), attempt=0, done=False)
    entry["attempt"] += 1
    entry["retry_at"] = (now + timedelta(seconds=RETRY)).isoformat()
    save(path, entry)
    try:
        result = run(root, 212)
    except Exception:
        result = dict(complete=False, error="scan_unavailable")
    finished = datetime.now(timezone.utc)
    retry_at = finished + timedelta(seconds=RETRY)
    entry.update(done=result["complete"], retry_at=retry_at.isoformat())
    save(path, entry)
    print(json.dumps(dict(event="8i_daily_census", attempt=entry["attempt"], **result)), flush=True)
    if entry["done"] or entry["attempt"] >= 2:
        return tomorrow
    return min(tomorrow, retry_at)


def daily():
    require(os.getenv("CENTURION_DAILY_CENSUS") == "1"
            and os.getenv("AGENT_TOWN_AGENT_REF") == "centurion-zenith"
            and os.getuid() == 10001)
    private_directory(STATE)
    with (STATE / "daily.lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        # Give the sibling loopback broker time to bind during a rollout.
        for _ in range(45):
            try:
                with socket.create_connection(("127.0.0.1", 8768), timeout=1):
                    break
            except OSError:
                time.sleep(2)
        while True:
            deadline = tick(STATE, datetime.now(timezone.utc))
            delay = (deadline - datetime.now(timezone.utc)).total_seconds()
            time.sleep(max(1, min(300, delay)))


if __name__ == "__main__":
    os.umask(0o077)
    parser = argparse.ArgumentParser()
    parser.add_argument("--daily", required=True, action="store_true")
    parser.parse_args()
    try:
        daily()
    except Exception:
        print(json.dumps(dict(event="8i_daily_census", complete=False, error="scheduler_unavailable")), flush=True)
        raise SystemExit(1)
