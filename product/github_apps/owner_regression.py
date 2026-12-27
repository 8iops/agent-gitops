import json
from pathlib import Path

order = json.loads(Path("result.json").read_text())["order"]
if order["path"] == "runtime/agent-town/bridge.py" and order["first"] == 58:
    import runpy
    check = runpy.run_path('runtime/agent-town/bridge.py')['usage_window_error']
    assert check({'codexErrorInfo': 'usageLimitExceeded', 'message': '已达到使用上限'}), 'missed structured usageLimitExceeded'
    assert check({'code': 'usage_limit_reached'})
    assert not check({'message': 'HTTP status 402 Payment Required'})
    assert not check({'codexErrorInfo': 'other', 'message': 'HTTP status 429 tokens per minute exceeded'})
if order["path"] == "runtime/agent-town/bridge.py" and order["first"] == 67:
    import runpy
    check = runpy.run_path('runtime/agent-town/bridge.py')['budget_error']
    assert not check({'status_code': 4020, 'message': 'invalid request'}), '4020 is not HTTP 402'
    assert not check({'message': 'HTTP status 4021'})
    assert check({'status_code': 402})
    assert check({'message': 'HTTP status 402 Payment Required'})
    assert check({'code': 'budget_exceeded'})
