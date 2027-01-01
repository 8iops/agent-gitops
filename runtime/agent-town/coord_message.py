"""Readable GitHub comments with a lossless machine record for trusted readers.

HTML comments hide delivery data in rendered Markdown, not from anyone who can
read the raw comment. Caller-side identity, fencing and digest checks still apply.
"""
import base64
import json
import re
import zlib

KINDS = {"8i-multi-v1", "8i-solution-v1", "8i-review-v1", "8i-evidence-reply-v1", "8i-interest-v1"}
TRAILER = re.compile(r"\n\n<!-- (8i-[a-z-]+-v1):([A-Za-z0-9+/]+=*) -->\Z")
MAX_BYTES = 65000
# A colleague's question or answer. The names are written by our own code.
CHAT = re.compile(r'^<!-- 8i-coordinator-v1:[a-f0-9]{64} -->\n\[(?:回复|问) ([A-Za-z]+)\]\([^)\s]*\)：')


def _prose(text):
    text = " ".join(text.split())
    text = re.sub(r"(?i)(?<![a-z0-9])[a-f0-9]{16,}(?![a-z0-9])", "", text)
    text = re.sub(r"(?i)(?:[0-9,]+\s*(?:tokens?|令牌)|(?:tokens?|令牌|哈希|sha256|digest|hash|fence)"
                  r"\s*[:：=]?\s*[0-9,]+)", "", text)
    text = re.sub(r"(?i)(?<![a-z0-9])(?:sha256|digest|hash|fence|哈希)\s*[:：=]", "", text)
    return text.replace("```", "｀｀｀").replace("~~~", "～～～").translate(str.maketrans({"<": "＜", ">": "＞", "@": "＠"})).strip()


def _display(kind, data):
    if kind == "8i-multi-v1":
        worker = _prose(data["agent"]).capitalize()
        if "feedback" in data:
            return f"{worker} 会根据评审意见继续修改。"
        return f"{worker} 已接手。"
    if kind == "8i-solution-v1":
        solution = data["solution"]
        heading = "" if solution["changes"] else "建议暂缓修改。"
        if not solution["changes"] and solution.get("evidencePeer"):
            heading = f"请 {_prose(solution['evidencePeer']).capitalize()} 帮忙核实以下问题，结果交回原认领者。"
        lines = [heading, *(_prose(step) for step in solution["plan"])]
        return "\n\n".join(filter(None, lines))
    if kind == "8i-review-v1":
        review = data["review"]
        heading = "评审通过。" if review["approved"] else "建议修改后再评审。"
        return (heading + "\n\n" + _prose(review["notes"])).strip()
    if kind == "8i-evidence-reply-v1":
        return _prose(data["evidence"])
    return "我想跟进这个问题。"


def encode(prefix, payload, *, reason=None):
    kind = prefix.removesuffix("\n")
    if kind not in KINDS:
        raise ValueError("unknown comment kind")
    raw = json.dumps(payload, ensure_ascii=False, separators=(",", ":")).encode()
    if len(raw) > MAX_BYTES:
        raise ValueError("record too large")
    # Standard base64 cannot contain '--' or terminate an HTML comment.
    metadata = base64.b64encode(zlib.compress(raw)).decode("ascii")
    trailer = f"\n\n<!-- {kind}:{metadata} -->"
    budget = MAX_BYTES - len(trailer)
    if budget < 64:
        raise ValueError("record too large")
    text = (_prose(reason) if kind == "8i-interest-v1" and reason else _display(kind, payload)).encode()
    if len(text) > budget:
        text = text[:budget - 3].decode(errors="ignore").rstrip().encode() + "…".encode()
    return text.decode() + trailer


def decode(body):
    """Return the legacy wire representation. Ordinary comments pass through."""
    match = TRAILER.search(body)
    if not match or match[1] not in KINDS or len(body) > MAX_BYTES:
        return body
    try:
        stream = zlib.decompressobj()
        raw = stream.decompress(base64.b64decode(match[2], validate=True), MAX_BYTES + 1)
        if not stream.eof or stream.unused_data or len(raw) > MAX_BYTES:
            return body
        return match[1] + "\n" + raw.decode()
    except (ValueError, zlib.error):
        return body


def visible(body):
    """Exclude machine records from the conversation sent to the model."""
    raw = decode(body)
    if raw != body:
        return body.rsplit("\n\n<!-- ", 1)[0]
    kind, _, text = body.partition("\n")
    if kind not in KINDS:
        return body
    try:
        payload = json.loads(text)
        if kind == "8i-evidence-reply-v1":
            return _prose(payload["evidence"])
        return _display(kind, payload)
    except (ValueError, KeyError, TypeError, AttributeError, RecursionError):
        return ""
