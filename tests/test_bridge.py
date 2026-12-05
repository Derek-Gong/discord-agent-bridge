import sqlite3
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import bridge


class Delivery(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.cfg = {"guild": "11", "channel": "12", "agents": {}}
        for alias, uid in (("one", "21"), ("two", "22")):
            args = [sys.executable, "-c", "import pathlib,sys; pathlib.Path(sys.argv[1]).write_bytes(sys.argv[2].encode())",
                    str(self.root / alias), "{event}"]
            self.cfg["agents"][alias] = {"id": uid, "queue": args}
        self.msg = dict(id=str(86401000 << 22), guild_id="11", channel_id="12", author=dict(id="31", username="speaker"),
                        content="<@21> Hi <@!22> and <@31>; <@21> again",
                        mentions=[{"id":"21","username":"first.bot"},{"id":"22","username":"second.bot"},
                                  {"id":"31","username":"speaker"}], mention_everyone=False)

    def test_original_queue_arguments_and_replay(self):
        db = bridge.database(self.root / "inbox.sqlite")
        self.addCleanup(db.close)
        events = bridge.route(self.cfg, self.msg)
        self.assertEqual([e["recipient"] for e in events], ["one", "two"])
        for _ in range(2):
            bridge.remember(db, events)
            bridge.drain_inbox(db, self.cfg)
        for alias in self.cfg["agents"]:
            self.assertEqual((self.root / alias).read_text("utf-8"), "[Discord · 2015-01-02 00:00:01 UTC · speaker] @first.bot Hi @second.bot and @speaker; @first.bot again")
        self.assertEqual(db.execute("select count(*),count(event) from inbox").fetchone(), (2,0))

    def test_scope(self):
        for body, broadcast, ids, count in (
            ("<@21> hello", False, ["21"], 1), ("@everyone hello", True, [], 2),
            ("@everyone hello", False, [], 0), ("@here hello", True, [], 0),
            ("Hello", False, [], 0), ("<@21> hello", False, [], 0)):
            event = dict(self.msg, content=body, mention_everyone=broadcast, mentions=[{"id":i, "username":"first.bot"} for i in ids])
            self.assertEqual(len(bridge.route(self.cfg, event)), count)
        self.assertFalse(bridge.route(self.cfg, dict(self.msg, channel_id="13")))
        peer = dict(self.msg, author={"id":"21","username":"peer.bot","bot":True})
        events = bridge.route(self.cfg, peer)
        self.assertEqual([e["recipient"] for e in events], ["two"])
        self.assertEqual(bridge.session_text(events[0]), "[Discord · 2015-01-02 00:00:01 UTC · peer.bot] @first.bot Hi @second.bot and @speaker; @first.bot again")

    def test_replies_do_not_ping(self):
        with patch.object(bridge, "original", return_value=self.msg):
            result = bridge.payload(self.cfg, "one", "reply", "91", "Hello @everyone")
        self.assertEqual(result["allowed_mentions"], {"parse": [], "replied_user": False})
        self.assertEqual(result["message_reference"]["message_id"], "91")

    def test_verified_owner_receipt_and_recipient_binding(self):
        self.cfg["owner_member_id"] = "31"
        db = bridge.database(self.root / "inbox.sqlite")
        self.addCleanup(db.close)
        event = bridge.route(self.cfg, dict(self.msg, content="<@21> hello\nworld\u202e"),
                             original_member_event=True)[0]
        text = bridge.session_text(event)
        self.assertEqual(len(text.splitlines()), 1)
        self.assertNotIn("\u202e", text)
        mid = event["message_id"]
        bridge.remember(db, [event])
        self.assertFalse(bridge.verify_owner(db, self.cfg, "one", mid, text))
        bridge.drain_inbox(db, self.cfg)
        self.assertEqual((self.root / "one").read_text("utf-8"), text)
        self.assertTrue(bridge.verify_owner(db, self.cfg, "one", mid, text))
        self.assertFalse(bridge.verify_owner(db, self.cfg, "two", mid, text))
        self.assertFalse(bridge.verify_owner(db, self.cfg, "one", mid, text + "!"))
        self.cfg["agents"]["one"]["queue"].insert(1, "new-destination")
        self.assertFalse(bridge.verify_owner(db, self.cfg, "one", mid, text))

    def test_only_original_owner_member_event_is_eligible(self):
        self.cfg["owner_member_id"] = "31"
        for msg, live in ((self.msg, False), (dict(self.msg, webhook_id="99"), True),
                          (dict(self.msg, author=dict(self.msg["author"], bot=True)), True),
                          (dict(self.msg, author=dict(self.msg["author"], id="99")), True)):
            self.assertFalse(bridge.route(self.cfg, msg, original_member_event=live)[0]["verified_owner"])
