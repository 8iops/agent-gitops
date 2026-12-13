import unittest
from unittest.mock import Mock, patch

from product.github_apps import hosted


class HostedIdentityTests(unittest.TestCase):
    def test_role_issue_read(self):
        for slug in ("8i-pulsar", "8i-redshift"):
            app_id = hosted.CATALOG["apps"][slug]["id"]
            binding = dict(slug=slug, app_id=app_id, installation_id=9, org_id=5, org="example",
                           repo="source", repo_id=7, number=2, issue_id=12)
            for issue_id in (12, 13):
                auth = Mock(side_effect=[
                    dict(slug=slug, id=app_id),
                    dict(app_id=app_id, id=9, suspended_at=None, target_type="Organization",
                         account=dict(login="example", id=5), repository_selection="selected"),
                    dict(token="fixture", permissions={"issues": "read"})])
                api = Mock(side_effect=[dict(id=7, owner=dict(id=5)),
                                        dict(number=2, id=issue_id, state="open"), None])
                with patch.object(hosted, "github_api", side_effect=[auth, api]), patch.object(
                        hosted, "assertion", return_value="fixture") as signer:
                    if issue_id == 12:
                        receipt = hosted.run(slug, binding, "fixture", "verify")
                        self.assertEqual(receipt["actor"], slug + "[bot]")
                    else:
                        with self.assertRaises(ValueError):
                            hosted.run(slug, binding, "fixture", "verify")
                    signer.assert_called_once_with("fixture", app_id)
                    api.assert_called_with("DELETE", "/installation/token", None)
                    auth.assert_called_with("POST", "/app/installations/9/access_tokens",
                                            {"repository_ids": [7], "permissions": {"issues": "read"}})

    def test_reject_cross_role_before_signing(self):
        with patch.object(hosted, "assertion") as signer:
            with self.assertRaises(ValueError):
                hosted.run("8i-pulsar", {"slug": "8i-installer"}, "", "verify")
            signer.assert_not_called()

    def test_no_changes_during_verify(self):
        grant = dict(org="example", org_id=5, slug="8i-pulsar", app_id=6197629, client_id="example",
                     repositories=["source"], issues="write", enterprise="example")
        target = dict(grant=grant, installation_id=9, previous={"source": 7}, desired={"other": 8})
        binding = dict(enterprise="example", targets=[target])
        def unexpected_change(g, action, api, *args, **kwargs):
            api("PATCH", "/unexpected", {})
        api = Mock()
        with patch.object(hosted, "transition", side_effect=unexpected_change):
            with self.assertRaises(ValueError):
                hosted.installation_task(api, binding, "verify")
        api.assert_not_called()

    def test_restore_on_unconfirmed_removal(self):
        grant = dict(org="example", org_id=5, slug="8i-pulsar", app_id=6197629, client_id="example",
                     repositories=["source", "keep"], issues="write", enterprise="example")
        baseline = {"source": 7, "keep": 8}
        target = dict(grant=grant, installation_id=9, previous=baseline, probe="source")
        binding = dict(enterprise="example", targets=[target])
        with patch.object(hosted, "transition", side_effect=[
                {"status": "verified"}, OSError("uncertain"), {"status": "verified"}]) as transition:
            with self.assertRaises(OSError):
                hosted.installation_task(Mock(), binding, "roundtrip")
        self.assertEqual(transition.call_count, 3)
        self.assertEqual(transition.call_args_list[1].kwargs["desired"], {"keep": 8})
        self.assertEqual(transition.call_args_list[2].kwargs["desired"], baseline)
