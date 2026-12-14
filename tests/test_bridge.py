import sqlite3
import sys
import tempfile
import unittest
import asyncio
from types import SimpleNamespace
from unittest.mock import AsyncMock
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

    def reply(self, **overrides):
        m = dict(self.msg, type=19, content="quiet reply", mentions=[],
                 message_reference={"channel_id":"12","message_id":"90"},
                 referenced_message={"id":"90","channel_id":"12","author":{"id":"21","bot":True}})
        return dict(m, **overrides)

    def test_reply_without_ping_and_reply_back(self):
        for mentions in ([], [{"id":"21","username":"first.bot"}]):
            m = self.reply(mentions=mentions)
            e, = bridge.route(self.cfg, m)
            self.assertEqual((e["recipient"], e["address"], e["message_id"]), ("one","reply",m["id"]))
            self.assertEqual(bridge.session_text(e), "[Discord · 2015-01-02 00:00:01 UTC · speaker] quiet reply")
            with patch.object(bridge,"request",return_value=m):
                result = bridge.payload(self.cfg, "one", "reply", m["id"], "OK")
                self.assertFalse(result["allowed_mentions"]["replied_user"])
                with self.assertRaises(ValueError):
                    bridge.payload(self.cfg, "two", "reply", m["id"], "OK")

    def test_target_union_excludes_self_and_deduplicates(self):
        for m in (self.reply(content="<@21> <@22>",mentions=self.msg["mentions"]),
                  self.reply(content="@everyone",mention_everyone=True),
                  self.reply(content="<@22>",mentions=[{"id":"22"}])):
            self.assertEqual([e["recipient"] for e in bridge.route(self.cfg, m)],["one","two"])
        self.assertFalse(bridge.route(self.cfg, self.reply(author={"id":"21","username":"self","bot":True})))
        with sqlite3.connect(":memory:") as db:
            db.execute("CREATE TABLE inbox (channel,mid,recipient,event, PRIMARY KEY(channel,mid,recipient))")
            for _ in range(2):
                bridge.remember(db,bridge.route(self.cfg,m))
            self.assertEqual(db.execute("SELECT count(*) FROM inbox").fetchone()[0],2)

    def test_parent_cannot_grant_owner_authority(self):
        self.cfg["owner_member_id"]="31"
        self.assertTrue(bridge.route(self.cfg,self.reply(),original_member_event=True)[0]["verified_owner"])
        self.assertFalse(bridge.route(self.cfg,self.reply())[0]["verified_owner"])
        bot=self.reply(author={"id":"22","username":"sender","bot":True})
        self.assertFalse(bridge.route(self.cfg,bot,original_member_event=True)[0]["verified_owner"])

    def test_only_same_channel_native_parent(self):
        m=self.reply()
        p=m["referenced_message"]
        ref=m["message_reference"]
        for override in ({"type":0},{"message_snapshots":[{}]},{"message_reference":dict(ref,type=1)},
                         {"message_reference":dict(ref,channel_id="13")},
                         {"message_reference":dict(ref,guild_id="10")},{"referenced_message":None},
                         *({"referenced_message":dict(p,**bad)} for bad in
                           (dict(id="19"),dict(webhook_id="8"),dict(guild_id="13"),dict(channel_id="13"),
                            dict(author={"id":"21","bot":False}),dict(author={"id":"31","bot":True})))):
            self.assertFalse(bridge.route(self.cfg,self.reply(**override)))
        explicit=self.reply(referenced_message=None,content="<@22>",mentions=[{"id":"22"}])
        self.assertEqual([e["recipient"] for e in bridge.route(self.cfg,explicit)],["two"])

    def test_rest_missing_parent_fetches_once_but_deleted_does_not(self):
        msg = self.reply()
        p = msg.pop("referenced_message")
        with patch.object(bridge,"request",side_effect=[dict(msg),p]) as get:
            self.assertEqual(bridge.route(self.cfg,bridge.original(self.cfg,msg["id"]))[0]["recipient"],"one")
            self.assertEqual(get.call_count,2)
        with patch.object(bridge,"request",return_value=dict(msg,referenced_message=None)) as get:
            self.assertFalse(bridge.route(self.cfg,bridge.original(self.cfg,msg["id"])))
            self.assertEqual(get.call_count,1)

    def test_live_reference_resolution_and_missing_parent(self):
        ns=SimpleNamespace
        guild=ns(id=11)
        channel=ns(id=12,fetch_message=AsyncMock())
        p=ns(id=90,channel=channel,guild=guild,webhook_id=None,author=ns(id=21,bot=True))
        ref=ns(channel_id=12,message_id=90,guild_id=11,type=ns(value=0),resolved=p)
        live=ns(reference=ref,guild=guild,channel=channel,type=ns(value=19),message_snapshots=[],id=91)
        read=lambda:asyncio.run(bridge.gateway_reference(live,"11","12"))
        expected=read()
        self.assertEqual(bridge.route(self.cfg,dict(self.msg,mentions=[],content="Hi",**expected))[0]["recipient"],"one")
        channel.fetch_message.assert_not_called()
        ref.resolved=None
        channel.fetch_message.return_value=p
        self.assertEqual(read(),expected)
        channel.fetch_message.assert_awaited_once_with(90)
        channel.fetch_message.side_effect=TimeoutError
        self.assertNotIn("referenced_message",read())
        ref.channel_id=77
        self.assertEqual(read(),{})
        self.assertEqual(channel.fetch_message.await_count,2)

    def test_quiet_reply_names_second_agent(self):
        self.cfg["agents"]["two"]["username"]="second.bot"
        msg=self.reply(content="<@!22> please check")
        result=bridge.route(self.cfg,msg)
        self.assertEqual([e["recipient"] for e in result],["one","two"])
        self.assertIn("@second.bot please check",bridge.session_text(result[1]))
        self.assertFalse(bridge.route(self.cfg,dict(msg,type=0,referenced_message=None)))
        self.assertFalse(bridge.route(self.cfg,dict(msg,message_reference=dict(channel_id="88",message_id="90"))))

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
