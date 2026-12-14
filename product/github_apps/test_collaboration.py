import unittest
from unittest.mock import Mock
from product.github_apps.collaboration import handoff, target


class HandoffTests(unittest.TestCase):
    def test_dynamic_issue_and_replay(self):
        for n in (1, 575, 10001):
            url = f"https://github.com/customer/project/issues/{n}"
            task = target({"org": "customer", "repo": "project"}, url)
            self.assertEqual(task, ("customer/project", n))
            for role in ("8i-pulsar", "8i-redshift"):
                api = Mock(side_effect=[{"number": n, "id": n, "state": "open", "html_url": url},
                    [{"user": {"login": role + "[bot]"}, "body": f"<!-- eighti:issue:{n}:v1 -->", "id": 42}]])
                self.assertEqual(handoff(api, role, task)["comment"], 42)
                self.assertTrue(all(c.args[0] == "GET" for c in api.call_args_list))

    def test_other_installation(self):
        with self.assertRaises(ValueError):
            target({"org": "customer", "repo": "project"}, "https://github.com/other/project/issues/1")
