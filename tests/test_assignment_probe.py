import importlib.util
from pathlib import Path
import pytest

spec = importlib.util.spec_from_file_location("transport", Path(__file__).resolve().parents[1] / "runtime/agent-town/event_transport.py")
transport = importlib.util.module_from_spec(spec)
spec.loader.exec_module(transport)


@pytest.mark.parametrize("role", ["courier", "host", "scout"])
def test_assignment_is_event_and_role_scoped(role):
    name = "town-test-" + role
    base = dict(readStatus="succeeded", organizationMatched=True,
                negativeAuthRejected=True, sharedTools="mail_query+fetch_issue")
    assert not transport.assignment_scope({"source_url": "https://github.com/8iops/agent-gitops/issues/999"}, name)
    transport.verified_probe(base, name, False)
    assignment = {"source_url": "https://github.com/8iops/agent-gitops/issues/999#issuecomment-7775398842"}
    assert transport.assignment_scope(assignment, name)
    proof = dict(base, assignmentCommentId=7775398842, mailProof="a" * 64)
    transport.verified_probe(proof, name, True)
    for invalid in (base, dict(proof, assignmentCommentId=7775398841),
                    dict(proof, assignmentCommentId=7775398842.0), dict(proof, mailProof="not-proof")):
        with pytest.raises(transport.Rejected):
            transport.verified_probe(invalid, name, True)
    for other in ("", "centurion-aurora"):
        with pytest.raises(transport.Rejected):
            transport.assignment_scope(assignment, other)
