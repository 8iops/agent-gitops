import unittest
from unittest.mock import Mock

from product.github_apps.standby import CATALOG, verify


class StandbyTests(unittest.TestCase):
    def test_verification_never_requests_installation_access(self):
        slug = "aurora-of-8i"
        app = dict(CATALOG["apps"][slug], slug=slug, owner={"login": "8iops"})
        api = Mock(side_effect=[app, []])
        verify(slug, api)
        self.assertEqual([c.args for c in api.call_args_list],
                         [("GET", "/app", None), ("GET", "/app/installations?per_page=1", None)])
        for invalid, installs in [(app, [{}]), (dict(app, id=-1), []),
                                  (dict(app, permissions={}), []), (dict(app, owner={"login": "other"}), [])]:
            with self.assertRaises(ValueError):
                verify(slug, Mock(side_effect=[invalid, installs]))
