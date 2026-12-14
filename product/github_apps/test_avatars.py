import unittest
from product.github_apps.avatars import agents


class Registrations(unittest.TestCase):
    def test_new_agent_only(self):
        apps = {name: {"id": 42} for name in ["8i-agent", "8i-installer", "8i-nova"]}
        self.assertEqual(list(agents({"app_owner": "8iops", "apps": apps})), [("8i-nova", 42)])

    def test_bad_registration(self):
        for owner, slug in [("customer", "8i-nova"), ("8iops", "8i-../other")]:
            with self.assertRaises(ValueError):
                list(agents({"app_owner": owner, "apps": {slug: {"id": 42}}}))
