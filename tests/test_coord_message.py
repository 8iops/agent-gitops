import base64
import json
from pathlib import Path
import sys
import zlib

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "runtime/agent-town"))
import coord_message as m


@pytest.mark.parametrize("kind,payload,expected", [
    ("8i-multi-v1", dict(agent="zenith"), "Zenith 已接手。"),
    ("8i-solution-v1", dict(solution=dict(changes=["private"], plan=["修复分页。"])), "修复分页。"),
    ("8i-review-v1", dict(review=dict(approved=False, notes="缺少空列表测试。")), "缺少空列表测试。"),
    ("8i-review-v1", dict(review=dict(approved=True, notes="已覆盖空列表。")), "评审通过。"),
    ("8i-evidence-reply-v1", dict(evidence="见 https://github.com/org/repo/issues/3#issuecomment-2"),
     "见 https://github.com/org/repo/issues/3#issuecomment-2"),
])
def test_readable_roundtrip(kind, payload, expected):
    payload.update(fence="a"*32, tokens=39257)
    legacy = kind + "\n" + json.dumps(payload)
    wire = m.encode(kind + "\n", payload)
    assert m.decode(legacy) == legacy
    assert m.visible(wire) == m.visible(legacy)
    assert expected in m.visible(wire)
    assert all(word not in wire for word in ("private", "a"*32, "39257", "tokens"))
    marker, blob = m.decode(wire).split("\n", 1)
    assert marker == kind and json.loads(blob) == payload


def test_reason_only_for_readers():
    reason = "我能复现分页错误。 123 tokens SHA256: " + "b"*64 + " <!-- --> @user"
    wire = m.encode("8i-interest-v1", dict(issue=5), reason=reason)
    assert m.visible(wire).startswith("我能复现分页错误。")
    assert all(word not in m.visible(wire) for word in ("<!--", "-->", "@user", "b"*64, "123", "tokens"))
    assert json.loads(m.decode(wire).split("\n")[1]) == dict(issue=5)


def test_unknown_and_malformed_trailers():
    for data in (b"bad", zlib.compress(b"x"*65536), zlib.compress(b"{}")+b"bad"):
        body = "见上文。\n\n<!-- 8i-review-v1:" + base64.b64encode(data).decode() + " -->"
        assert m.decode(body) == body
    assert m.visible("普通评论") == "普通评论"
