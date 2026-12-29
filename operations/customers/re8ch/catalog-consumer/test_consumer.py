import json
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

import consumer as c


class TestOwner(unittest.TestCase):
    def setUp(self):
        self.p = json.loads(Path(__file__).with_name("policy.json").read_text())
        self.client = c.Catalog.__new__(c.Catalog)
        self.client.policy = self.p
        self.client.binding = None
        self.client.entries = [
            {
                "serverRef": self.p["server"],
                "ownerOrganization": self.p["owner"],
                "toolName": v["name"],
                "revision": "v1",
                "definition": {
                    "toolRef": self.p["toolRef"],
                    "requiredScopes": list(v["scopes"]),
                },
            }
            for v in self.p["operations"].values()
        ]

    def test_missing_or_changed_scope(self):
        self.client.request = Mock()
        self.client.entries[0]["definition"]["requiredScopes"].append("mail.read")
        with self.assertRaises(c.Pending):
            self.client.authorize("contacts")
        self.client.entries = []
        with self.assertRaises(c.Pending):
            self.client.authorize("subscribe")
        self.client.request.assert_not_called()

    def test_binding_change_denied(self):
        self.client.binding = "collaboration://one"
        self.client.request = Mock(
            return_value={
                "bindingRef": "collaboration://two",
                "scopes": ["contacts.read"],
            }
        )
        with self.assertRaises(c.Pending):
            self.client.call("contacts")

    def test_readback(self):
        plan = {"noOp": False, "expectedState": "a", "planHash": "b"}
        self.client.call = Mock(
            side_effect=[plan, {"verified": True, "id": "business"}, {"noOp": True}]
        )
        self.assertEqual(
            self.client.write("write", {"email": self.p["email"]}), "verified"
        )
        self.assertEqual(self.client.call.call_args.kwargs["contactId"], "business")
        self.assertTrue(self.client.call.call_args_list[1].kwargs["apply"])

    def test_unknown_write_not_retried(self):
        self.client.call = Mock(
            side_effect=[
                {"noOp": False, "expectedState": "a", "planHash": "b"},
                TimeoutError(),
            ]
        )
        with self.assertRaises(TimeoutError):
            self.client.write("subscribe", {})
        self.assertEqual(self.client.call.call_count, 2)

    def test_personal_calendar_excluded(self):
        self.client.call = Mock(
            return_value={
                "items": [
                    {"name": "Personal", "id": "p", "myRights": {"mayReadItems": True}}
                ]
            }
        )
        with self.assertRaises(c.Pending):
            c.calendar(self.client, self.p)
        self.client.call.assert_called_once()

    def test_repeat_avoids_duplicates(self):
        self.client.call = Mock(
            side_effect=[
                {"items": [{"id": "a", "isDefault": True}]},
                {
                    "mayHaveMore": False,
                    "items": [{"emails": {"x": {"address": self.p["email"]}}}],
                },
            ]
        )
        self.assertEqual(c.contact(self.client, self.p), "existing")
        self.assertEqual(self.client.call.call_count, 2)
        self.client.call = Mock(return_value={"noOp": True})
        self.assertEqual(self.client.write("subscribe", {}), "unchanged")
        self.client.call.assert_called_once()

    def test_one_enrollment_with_narrower_calls(self):
        self.client.request_grant = Mock()
        self.client.enroll()
        self.client.request_grant.assert_called_once_with(
            ["calendar.read", "calendar.subscribe", "contacts.read", "contacts.write"]
        )
        self.client.authorize("calendars")
        self.client.request_grant.assert_called_with(["calendar.read"])

    def test_disabled(self):
        with patch.object(c, "Catalog") as factory:
            self.assertEqual(c.run({"enabled": False}), {"state": "paused"})
            factory.assert_not_called()

    def test_shared_calendar_handle(self):
        handle = "shared-" + "a" * 64
        row = {"name": self.p["calendar"], "id": handle, "isSubscribed": False}
        for state in (True, False):
            self.client.call = Mock(
                return_value={"items": [dict(row, isSubscribed=state)]}
            )
            self.client.write = Mock(return_value="unchanged")
            self.assertEqual(c.calendar(self.client, self.p), "unchanged")
            self.client.write.assert_called_once_with(
                "subscribe", {"calendarId": handle}
            )

    def test_unreadable_or_ambiguous_calendar(self):
        row = {
            "name": self.p["calendar"],
            "id": "shared-" + "b" * 64,
            "isSubscribed": False,
        }
        self.client.write = Mock()
        for rows in (
            [dict(row, id="personal")],
            [dict(row, id="shared-personal")],
            [dict(row, name=self.p["calendar"] + " ")],
            [dict(row, isSubscribed=0)],
            [dict(row, myRights={"mayReadItems": False})],
            [dict(row, myRights=None)],
            [{"name": row["name"], "id": row["id"]}],
            [row, dict(row, id="local", myRights={"mayReadItems": True})],
        ):
            self.client.call = Mock(return_value={"items": rows})
            with self.assertRaises(c.Pending):
                c.calendar(self.client, self.p)
            self.client.write.assert_not_called()

    def test_provider_contact_page(self):
        books = {"items": [{"id": "a", "isDefault": True}]}
        hit = {"emails": {"work": {"address": self.p["email"]}}}
        self.client.write = Mock(return_value="verified")
        for page in (
            {},
            {"Items": []},
            {"MayHaveMore": False},
            {"Items": [], "MayHaveMore": True},
            {"Items": None, "MayHaveMore": False},
            {"Items": [hit], "MayHaveMore": False, "items": []},
        ):
            self.client.call = Mock(side_effect=[books, page])
            with self.assertRaises(c.Pending):
                c.contact(self.client, self.p)
        self.client.call = Mock(
            side_effect=[books, {"Items": [hit], "MayHaveMore": False}]
        )
        self.assertEqual(c.contact(self.client, self.p), "existing")
        self.client.write.assert_not_called()
        for page in (
            {"Items": [], "MayHaveMore": False},
            {"items": [], "mayHaveMore": False},
        ):
            self.client.call = Mock(side_effect=[books, page])
            self.client.write.reset_mock()
            self.assertEqual(c.contact(self.client, self.p), "verified")
            self.client.write.assert_called_once()
