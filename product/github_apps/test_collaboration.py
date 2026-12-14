import unittest
from unittest.mock import Mock
from product.github_apps.collaboration import handoff, MARK, RED, PULSAR


class HandoffTests(unittest.TestCase):
    def test_replay_is_read_only(self):
        issue = {"id": 6836746671, "state":"open", "body":"AT-007b927-05",
                 "labels":[{"name":"agent:working"}], "comments":1}
        for actor in [PULSAR, RED]:
            api = Mock(side_effect=[issue, [{"user":{"login": actor}, "body":MARK, "id":42}]])
            self.assertEqual(handoff(api, actor[:-5], "reply")["comment"],42)
            self.assertTrue(all(c.args[0]=="GET" for c in api.call_args_list))

    def test_refuse_wrong_issue(self):
        api=Mock(return_value={"id": 1})
        with self.assertRaises(ValueError):
            handoff(api,"8i-pulsar","wake")
        api.assert_called_once()
