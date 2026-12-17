import unittest
from unittest.mock import Mock
from product.github_apps.collaboration import handoff, target


class HandoffTests(unittest.TestCase):
    def test_dynamic_issue_and_replay(self):
        for n in (1, 575, 10001):
            url = f"https://github.com/customer/project/issues/{n}"
            task = target({"org": "customer", "repo": "project"}, url)
            self.assertEqual(task, ("customer/project", n))
            for role in ("pulsar-of-8i", "redshift-of-8i"):
                api = Mock(side_effect=[{"number": n, "id": n, "state": "open", "html_url": url},
                    [{"user": {"login": role + "[bot]"}, "body": f"<!-- eighti:issue:{n}:v1 -->", "id": 42}]])
                self.assertEqual(handoff(api, role, task)["comment"], 42)
                self.assertTrue(all(c.args[0] == "GET" for c in api.call_args_list))

    def test_other_installation(self):
        with self.assertRaises(ValueError):
            target({"org": "customer", "repo": "project"}, "https://github.com/other/project/issues/1")

    def test_receipt_survives_rename(self):
        from product.github_apps.collaboration import receipt
        self.assertEqual(receipt(42, "pulsar-of-8i"), "<!-- eighti:mention:42:8i-pulsar -->")

    def test_address(self):
        from product.github_apps.collaboration import addressed, BOTS
        for a, b in (tuple(BOTS), tuple(reversed(BOTS))):
            row = dict(body=f"@{b}[bot] review", user=dict(login=a+"[bot]", type="Bot", id=BOTS[a]))
            self.assertEqual(addressed(row), b)
            self.assertIsNone(addressed(dict(row, body="@"+a)))
            self.assertIsNone(addressed(dict(row, body="> @"+b)))
            row["user"]["id"] = 1
            self.assertIsNone(addressed(row))
            row.update(user=dict(type="User"), author_association="NONE")
            self.assertIsNone(addressed(row))
            row.update(author_association="MEMBER")
            self.assertEqual(addressed(row), b)
