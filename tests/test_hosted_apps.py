import unittest
from unittest.mock import Mock, patch

from product.github_apps import hosted


class HostedIdentityTests(unittest.TestCase):
    def test_role_issue_read(self):
        for env, slug in (("8i-pulsar", "pulsar-of-8i"), ("8i-redshift", "redshift-of-8i")):
            app_id = hosted.CATALOG["apps"][slug]["id"]
            binding = dict(slug=env, app_id=app_id, installation_id=9, org_id=5, org="example",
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
                        receipt = hosted.run(env, binding, "fixture", "verify")
                        self.assertEqual(receipt["actor"], slug + "[bot]")
                    else:
                        with self.assertRaises(ValueError):
                            hosted.run(env, binding, "fixture", "verify")
                    signer.assert_called_once_with("fixture", app_id)
                    api.assert_called_with("DELETE", "/installation/token", None)
                    auth.assert_called_with("POST", "/app/installations/9/access_tokens",
                                            {"repository_ids": [7], "permissions": {"issues": "read"}})

    def test_reject_cross_role_before_signing(self):
        with patch.object(hosted, "assertion") as signer:
            with self.assertRaises(ValueError):
                hosted.run("pulsar-of-8i", {"slug": "8i-installer"}, "", "verify")
            signer.assert_not_called()

    def test_no_changes_during_verify(self):
        grant = dict(org="example", org_id=5, slug="pulsar-of-8i", app_id=6197629, client_id="example",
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
        grant = dict(org="example", org_id=5, slug="pulsar-of-8i", app_id=6197629, client_id="example",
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


class InstallTownTests(unittest.TestCase):
    @patch.dict(hosted.os.environ, GITHUB_REPOSITORY="8iops/agent-gitops", GITHUB_REF="refs/heads/main",
                GITHUB_REPOSITORY_OWNER_ID="7", GITHUB_REPOSITORY_ID="9")
    def test_additive_only(self):
        roles = ("courier-of-8i", "host-of-8i", "scout-of-8i")
        installs = [dict(id=i, app_slug=slug, app_id=hosted.CATALOG["apps"][slug]["id"],
                         client_id="client", repository_selection="selected",
                         permissions=hosted.CATALOG["apps"][slug]["permissions"])
                    for i, slug in enumerate(roles, 1)]
        target = dict(full_name="8iops/agent-gitops", id=9)
        selected = {i: [dict(full_name="8iops/existing", id=8)] for i in (1, 2, 3)}
        writes = []

        def api(method, url, data):
            path = url.split("?")[0]
            if method != "GET":
                self.assertEqual((method, data), ("PATCH", {"repositories": ["agent-gitops"]}))
                self.assertTrue(path.endswith("/repositories/add"))
                writes.append(path)
                selected[int(path.split("/")[-3])].append(target)
            elif path.endswith("/installations"):
                return installs
            elif path.endswith("/installable_organizations"):
                return [dict(login="8iops", id=7)]
            elif path.endswith("/accessible_repositories"):
                return [target, selected[1][0]]
            else:
                return selected[int(path.split("/")[-2])]

        targets = []
        for item in installs:
            extras = [(k, v) for k, v in item["permissions"].items() if k not in ("metadata", "issues")]
            grant = dict(org="8iops", org_id=7, slug=item["app_slug"], app_id=item.pop("app_id"),
                         client_id="client", repositories=["existing", "agent-gitops"],
                         issues="write", enterprise="example", approved_permissions=extras)
            targets.append(dict(grant=grant, installation_id=item["id"], previous={"existing": 8},
                                desired={"existing": 8, "agent-gitops": 9}))
        binding = {"enterprise": "example", "targets": targets}
        with self.assertRaises(ValueError):
            hosted.bind_town(api, dict(binding, targets=[]))
        with self.assertRaises(ValueError):
            hosted.bind_town(api, binding)
        self.assertEqual(writes, [])
        binding["allowed_action"] = "bind-town"
        for status in ("added", "selected"):
            self.assertEqual(hosted.bind_town(api, binding)["roles"], dict.fromkeys(roles, status))
        self.assertEqual(len(writes), 3)
        installs[0]["client_id"] = "wrong"
        with self.assertRaises(ValueError):
            hosted.bind_town(api, binding)
        installs[0]["client_id"] = "client"
        installs[0]["app_id"] = 1
        with self.assertRaises(ValueError):
            hosted.bind_town(api, binding)
        self.assertEqual(len(writes), 3)
