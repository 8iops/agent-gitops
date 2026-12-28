"""Local portfolio threads. No model text, grants, commands or credentials in the journal."""
from collections import Counter
from functools import lru_cache
import hashlib
import json
from pathlib import Path

ROUTES = dict(network="pillars-infra", identity="biziops", storage="strata-silica",
              automation="8iops", compute="compute", observability="siren")
LINES = {"operations":"运营渠道、内容发布和效果反馈", "commerce":"订单、履约和交易一致性",
         "software":"版本兼容、用户操作和回归", "creative":"配方、算力和结果可复现性"}
PRODUCTS = {"re8ch/mobile-device-remote-operations": "software",
         "re8ch/user-hub":"software", "re8ch/emprico":"software",
            "re8ch/comfy-cloud":"creative", "re8ch/content-publishing-ops":"operations",
            "re8ch/payment-audit-worker":"commerce"}
FOCUS = {
 "merged_pending_acceptance": (0, "关联改动已合并，验收未确认", "逐项比对原验收、合并 SHA、CI 与运行证据；缺项保留"),
 "changes_requested": (1, "PR 有未处理意见", "修复已证实的问题并请求原审核方复核"),
 "merge_conflict": (2, "PR 有冲突", "核对目标分支和变更归属，复测后交叉审核"),
 "approved_pr": (3, "PR 已获审核", "复查最新提交、必需检查与合并权限"),
 "open_pr": (4, "PR 尚未交付", "确认草稿、审核人、阻塞检查和重复工作"),
 "pending_review": (5, "已有 PR", "跟随原 PR，不重复开工"),
 "closed_unmerged": (6, "关联 PR 未合并", "查明拒绝或替代原因，保留未交付项"),
 "discussion_pool": (8, "讨论待核实", "提炼共识与未决问题，先查已有任务；不得按引用自动归档"),
 "no_reference": (7, "缺少关闭引用", "核对历史提交、重复项和真实复现，先验收再安排新工作"),
}
@lru_cache(maxsize=1)
def policies():
    data = json.loads(Path(__file__).with_name("coordinator_routes.json").read_text())
    if set(data) != set(ROUTES.values()) or not all(
            all(p.get(k) for k in ("stance","boundary","acceptance","sources"))
            for p in data.values()):
        raise ValueError("incomplete route policy")
    return data


def brief(slug):
    slug = slug.lower()
    org = slug.partition("/")[0]
    role = {"siren-observer":"siren", "atlantic":"compute"}.get(org, org)
    if slug == "re8ch/service-backend":
        role = "compute"
    profile = policies().get(role)
    focus = (profile["stance"] + profile["boundary"] + profile["acceptance"] if profile else
             LINES.get(PRODUCTS.get(slug), "独立产品交付") + "。产品仅声明资源需求，不接管提供方。")
    return (focus + " 优先收束已有任务。新增能力先核实讨论决议。按需独立核验网络、身份、存储、算力、自动化与运行告警的归属及回执。"
            "跨组织仅用获授权的路由。缺授权就报告依赖。总结聚焦原问题、已验证证据、阻碍、下一步和验收缺口，不扩大范围。")


def update(previous, state):
    profiles = policies()
    stamp = state["observed_at"]
    prior = previous.get("coordination", {})
    threads = dict(prior.get("threads", {}))
    touched, queues, inbox = set(), {}, {}
    counts = Counter()
    for repo in state["repos"].values():
        if repo["status"] != "ok" or repo["archived"]:
            continue
        owner = repo.get("route") or "product"
        line = repo.get("line") or ""
        for ref, record in repo["records"].items():
            key = f'{repo["id"]}/{ref}'
            touched.add(key)
            old = threads.get(key, {})
            rank, problem, action = min((FOCUS[t] for t in record["tags"] if t in FOCUS),
                                         default=(9, "证据不足", "回读来源"))
            resources = sorted(set(record.get("resources", [])))
            roles = {ROUTES[r] for r in resources if r in ROUTES}
            # One dependency per provider and original item. Labels never imply authority.
            deps = {r:dict(request_key=f"{key}/{r}", gate="needs_verified_receipt",
                           acceptance=profiles[r]["acceptance"]) for r in sorted(roles)}
            # Composite identity survives a rename; every real change starts a fresh review.
            version = hashlib.sha256(json.dumps([record["digest"], owner, line, deps,
                profiles.get(owner)], sort_keys=True).encode()).hexdigest()
            changed = old.get("version") != version or old.get("state") != "open"
            history = list(old.get("history", []))
            if changed:
                history.append(dict(at=stamp, problem=problem, version=version))
            focus = dict(owner=owner, line=line, problem=problem, next_step=action,
                         dependencies=deps, version=version, state="open",
                         history=history[-12:], first_seen=old.get("first_seen", stamp),
                         last_change=stamp if changed else old["last_change"])
            for provider, request in deps.items():
                if provider != owner:
                    inbox.setdefault(provider, []).append(dict(
                        parent=key, owner=owner, version=version, **request))
            threads[key] = focus
            counts["new_or_changed" if changed else "unchanged"] += 1
            counts["dependencies"] += len(deps)
            queue = owner if owner != "product" else "product/" + str(repo["id"])
            queues.setdefault(queue, []).append((rank,focus["last_change"],key))
    for key in threads.keys() - touched:
        # Neither lost visibility nor disappearance establishes delivery.
        reason = "verify_resolution" if state["inventory_ok"] and any(
            str(r.get("id")) == key.split("/")[0] and r["status"] == "ok" and not r["archived"]
            for r in state["repos"].values()) else "visibility_hold"
        threads[key] = dict(threads[key], state=reason)
        counts[reason] += 1
    state["coordination"] = dict(schema=1, profiles=profiles, lines=LINES, threads=threads, dependency_inbox=inbox,
        focus={owner:[t[2] for t in sorted(rows)[:3]] for owner,rows in queues.items()})
    return dict(counts)
