"""Mention- and reply-directed Discord transport for existing agent sessions."""
import argparse
from datetime import datetime, timedelta, timezone
import asyncio
import hashlib
import json
import os
from pathlib import Path
import re
import sqlite3
import subprocess
import sys
import time
import unicodedata
from urllib.request import Request, urlopen
from urllib.error import URLError

from reply_target import gateway_reference, parent_id, reply_author


def load(path):
    config = json.loads(Path(path).read_text(encoding="utf-8-sig"))
    ids = [a["id"] for a in config["agents"].values()]
    if not ids or len(set(ids)) != len(ids) or not all(
        isinstance(i, str) and i.isascii() and i.isdigit()
        for i in [config["guild"], config["channel"], *ids]
    ):
        raise ValueError("Configure numeric guild, channel and distinct bot IDs")
    for agent in config["agents"].values():
        args = agent["queue"]
        if not isinstance(args, list) or len(args) < 2 or args[1:].count("{event}") != 1:
            raise ValueError("Queue requires an executable and one {event} argument")
    owner = config.get("owner_member_id")
    if owner is not None and (not isinstance(owner, str) or not re.fullmatch("[0-9]{1,20}", owner) or owner in ids):
        raise ValueError("owner_member_id must be a Discord member ID distinct from all bot IDs")
    return config


def route(config, message, *, original_member_event=False):
    if message.get("guild_id") != config["guild"] or message["channel_id"] != config["channel"]:
        return []
    author = message["author"]
    content = message.get("content", "")
    mentioned = {m["id"]: m.get("username") for m in message["mentions"]}
    broadcast = message["mention_everyone"] and re.search(r"(?<!\w)@everyone(?!\w)", content)
    kind = "webhook" if message.get("webhook_id") else "bot" if author.get("bot") else "member"
    target = reply_author(message, config["guild"], config["channel"])
    native_reply = bool(parent_id(message, config["guild"], config["channel"]))
    names = mentioned.copy()
    if native_reply:
        for alias, agent in config["agents"].items():
            names.setdefault(agent["id"], agent.get("username") or alias)
    events = []
    for alias, agent in config["agents"].items():
        direct = (agent["id"] in mentioned or native_reply) and re.search(r"<@!?" + agent["id"] + ">", content)
        reply = target == agent["id"]
        if author["id"] == agent["id"] or not (direct or reply or broadcast):
            continue
        owner = config.get("owner_member_id")
        events.append(dict(version=1, guild=config["guild"], channel=config["channel"],
                           message_id=message["id"], author_id=author["id"], username=author["username"], source=kind,
                           provenance_enabled=bool(owner),
                           verified_owner=bool(owner and original_member_event and kind == "member" and author["id"] == owner),
                           recipient=alias, address="direct" if direct else "reply" if reply else "everyone",
                           body=content, mention_names=names, attachment_count=len(message.get("attachments", []))))
    return events


def database(path):
    db = sqlite3.connect(path, timeout=10)
    db.execute("""CREATE TABLE IF NOT EXISTS inbox (
        channel TEXT, mid TEXT, recipient TEXT, event TEXT,
        PRIMARY KEY(channel,mid,recipient))""")
    db.execute("""CREATE TABLE IF NOT EXISTS outbox (
        guild TEXT, channel TEXT, sender TEXT, op TEXT, target TEXT, body TEXT,
        state TEXT DEFAULT 'pending', receipt TEXT)""")
    db.execute("""CREATE TABLE IF NOT EXISTS owner_receipt (
        guild TEXT, channel TEXT, mid TEXT, recipient TEXT, author TEXT, destination TEXT, digest TEXT,
        PRIMARY KEY(guild,channel,mid,recipient))""")
    return db


def session_text(event):
    names = event.get("mention_names", {})
    clean = re.sub(r"<@!?(\d+)>", lambda m: "@" + names[m[1]] if names.get(m[1]) else m[0], event["body"])
    epoch = datetime(2015, 1, 1, tzinfo=timezone.utc)
    sent = epoch + timedelta(milliseconds=int(event["message_id"]) >> 22)
    if event.get("provenance_enabled"):
        source = "verified owner" if event.get("verified_owner") else "ordinary sender"
        link = f"https://discord.com/channels/{event['guild']}/{event['channel']}/{event['message_id']}"
        def quoted(value):
            return "".join(json.dumps(c)[1:-1] if unicodedata.category(c) in {"Cc","Cf","Cs","Zl","Zp"} else c
                           for c in json.dumps(value, ensure_ascii=False))
        return f"[Discord · {sent:%Y-%m-%d %H:%M:%S} UTC · {source}] {link} username={quoted(event['username'])} body={quoted(clean)}"
    return f"[Discord · {sent:%Y-%m-%d %H:%M:%S} UTC · {event['username']}] {clean}"


def remember(db, events):
    with db:
        db.executemany("INSERT OR IGNORE INTO inbox VALUES (?,?,?,?)",
                       [(e["channel"], e["message_id"], e["recipient"], json.dumps(e, ensure_ascii=False))
                        for e in events])


def drain_inbox(db, config):
    rows = db.execute("SELECT mid,recipient,event FROM inbox WHERE channel=? AND event IS NOT NULL ORDER BY rowid",
                      (config["channel"],)).fetchall()
    for mid, alias, event in rows:
        try:
            envelope = json.loads(event)
            if envelope.get("verified_owner") and envelope["author_id"] != config.get("owner_member_id"):
                envelope["verified_owner"] = False
            message = session_text(envelope)
            args = [message if x == "{event}" else x for x in config["agents"][alias]["queue"]]
            proc = subprocess.run(args, timeout=25, capture_output=True, check=True)
        except (KeyError, OSError, subprocess.SubprocessError) as exc:
            print("queue pending", mid, alias, type(exc).__name__, flush=True)
            continue
        with db:
            if envelope.get("verified_owner") and envelope["guild"] == config["guild"]:
                db.execute("INSERT INTO owner_receipt VALUES(?,?,?,?,?,?,?)",
                           (config["guild"], config["channel"], mid, alias, envelope["author_id"],
                            json.dumps(config["agents"][alias]["queue"]), hashlib.sha256(message.encode()).hexdigest()))
            db.execute("UPDATE inbox SET event=NULL WHERE channel=? AND mid=? AND recipient=?",
                       (config["channel"], mid, alias))
        warning = b"warning" in (proc.stdout + proc.stderr).lower()
        print("wake-unconfirmed" if warning else "queued", mid, alias, flush=True)


def request(method, path, payload=None):
    data = json.dumps(payload).encode() if payload is not None else None
    req = Request("https://discord.com/api/v10" + path, data=data, method=method,
                  headers={"Authorization": "Bot " + os.environ["DISCORD_BOT_TOKEN"],
                           "Content-Type": "application/json", "User-Agent": "DiscordBot (agent-bridge, 1.0)"})
    with urlopen(req, timeout=15) as response:
        return json.load(response)


def check_endpoint(config, alias):
    account = request("GET", "/users/@me")
    if not account.get("bot") or account["id"] != config["agents"][alias]["id"]:
        raise ValueError("Credential does not match selected bot")
    channel = request("GET", "/channels/" + config["channel"])
    if channel.get("guild_id") != config["guild"]:
        raise ValueError("Channel does not match configured guild")


def original(config, mid):
    if not re.fullmatch(r"[0-9]{1,20}", mid):
        raise ValueError("Expected a Discord message ID")
    base = "/channels/" + config["channel"] + "/messages/"
    msg = request("GET", base + mid)
    if msg.get("id") != mid or msg.get("channel_id") != config["channel"]:
        raise ValueError("Unexpected original message")
    msg.setdefault("guild_id", config["guild"])  # Channel membership checked at startup.
    ref = parent_id(msg, config["guild"], config["channel"])
    if ref and "referenced_message" not in msg:
        try:
            msg["referenced_message"] = request("GET", base + ref)
        except (URLError, OSError, TimeoutError):
            pass  # Explicit mentions can still be delivered.
    return msg


def payload(config, alias, op, target, body):
    if not body.strip():
        raise ValueError("Empty body")
    result = {"content": body, "allowed_mentions": {"parse": [], "replied_user": False}}
    if op == "send":
        bot = config["agents"][target]["id"]
        if target == alias:
            raise ValueError("Select a peer recipient")
        result["content"] = f"<@{bot}> {body}"
        result["allowed_mentions"]["users"] = [bot]
    elif op == "reply":
        if not any(e["recipient"] == alias for e in route(config, original(config, target))):
            raise ValueError("Original message must address this bot")
        result["message_reference"] = {"message_id": target, "fail_if_not_exists": True}
    else:
        raise ValueError("Unknown operation")
    if len(result["content"].encode("utf-16-le")) // 2 > 2000:
        raise ValueError("Message exceeds Discord length limit")
    return result


def post(config, alias, op, target, body):
    data = payload(config, alias, op, target, body)
    return request("POST", "/channels/" + config["channel"] + "/messages", data)["id"]


def publisher(config, alias, db):
    while True:
        db.execute("BEGIN IMMEDIATE")
        row = db.execute("""SELECT rowid,op,target,body FROM outbox WHERE guild=? AND channel=?
                         AND sender=? AND state='pending' ORDER BY rowid LIMIT 1""",
                         (config["guild"], config["channel"], alias)).fetchone()
        if row:
            db.execute("UPDATE outbox SET state='sending' WHERE rowid=?", (row[0],))
        db.commit()
        if not row:
            time.sleep(0.5)
            continue
        try:
            receipt = post(config, alias, *row[1:])
        except Exception as exc:
            print("inspect outbox row", row[0], type(exc).__name__, flush=True)
            continue
        with db:
            db.execute("UPDATE outbox SET state='posted',receipt=?,body=NULL WHERE rowid=?",
                       (receipt, row[0]))
        print("published", receipt, flush=True)


async def listen(config, state):
    import discord
    intents = discord.Intents.none()
    intents.guilds = intents.guild_messages = intents.message_content = True
    client = discord.Client(intents=intents, max_messages=None)
    writer = database(state)
    wake = asyncio.Event()

    @client.event
    async def on_ready():
        print("gateway ready", config["channel"], flush=True)
        wake.set()

    @client.event
    async def on_message(m):
        if not m.guild or str(m.channel.id) != config["channel"] or str(m.guild.id) != config["guild"]:
            return
        reference = await gateway_reference(m, config["guild"], config["channel"])
        events = route(config, dict(guild_id=str(m.guild.id), channel_id=str(m.channel.id), **reference,
                       id=str(m.id), content=m.content, webhook_id=m.webhook_id, attachments=m.attachments,
                       author=dict(id=str(m.author.id), username=m.author.name, bot=m.author.bot), mention_everyone=m.mention_everyone,
                       mentions=[{"id": str(u.id), "username": u.name} for u in m.mentions]),
                       original_member_event=(bool(config.get("owner_member_id")) and isinstance(m.author, discord.Member) and m.author.guild.id == m.guild.id
                           and not m.author.system and m.type in (discord.MessageType.default, discord.MessageType.reply)
                           and not m.message_snapshots and not (m.reference and m.reference.type == discord.MessageReferenceType.forward)))
        if events:
            remember(writer, events)
            wake.set()

    def drain():
        db = database(state)
        try:
            drain_inbox(db, config)
        finally:
            db.close()

    async def worker():
        while True:
            try:
                await asyncio.wait_for(wake.wait(), 30)
            except asyncio.TimeoutError:
                pass
            wake.clear()
            await asyncio.to_thread(drain)

    task = asyncio.create_task(worker())
    try:
        async with client:
            await client.start(os.environ["DISCORD_BOT_TOKEN"])
    finally:
        task.cancel()
        await asyncio.gather(task, return_exceptions=True)
        writer.close()


def verify_owner(db, config, alias, mid, text):
    return db.execute("""SELECT 1 FROM owner_receipt WHERE guild=? AND channel=? AND mid=?
                         AND recipient=? AND author=? AND destination=? AND digest=?""",
                      (config["guild"], config["channel"], mid, alias, config.get("owner_member_id"),
                       json.dumps(config["agents"][alias]["queue"]), hashlib.sha256(text.encode()).hexdigest())).fetchone() is not None


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--config", required=True)
    parser.add_argument("--as", dest="alias", required=True)
    commands = parser.add_subparsers(dest="cmd", required=True)
    for name in ("send", "reply", "stage", "publish", "replay", "listen", "verify-owner"):
        p = commands.add_parser(name)
        if name in ("listen", "stage", "publish", "replay", "verify-owner"):
            p.add_argument("--state", required=True)
        if name == "stage":
            p.add_argument("op", choices=["send", "reply"])
        if name in ("send", "reply", "stage", "replay", "verify-owner"):
            p.add_argument("target")
        if name in ("send", "reply", "stage"):
            p.add_argument("body")
    a = parser.parse_args()
    config = load(a.config)
    if a.alias not in config["agents"]:
        parser.error("unknown sender alias")
    if a.cmd == "verify-owner":
        text = sys.stdin.buffer.read().decode("utf-8").removesuffix("\n").removesuffix("\r")
        uri = Path(a.state).resolve().as_uri() + "?mode=ro"
        with sqlite3.connect(uri, uri=True) as db:
            if not verify_owner(db, config, a.alias, a.target, text):
                sys.exit("No matching verified owner delivery")
        print("Verified owner delivery")
        return
    if a.cmd == "stage":
        with database(a.state) as db:
            cur = db.execute("INSERT INTO outbox(guild,channel,sender,op,target,body) VALUES (?,?,?,?,?,?)",
                             (config["guild"], config["channel"], a.alias, a.op, a.target, a.body))
            print("staged", cur.lastrowid)
        return
    check_endpoint(config, a.alias)
    if a.cmd == "listen":
        asyncio.run(listen(config, a.state))
    elif a.cmd == "publish":
        publisher(config, a.alias, database(a.state))
    elif a.cmd == "replay":
        events = route(config, original(config, a.target))
        with database(a.state) as db:
            remember(db, events)
        print("addressed", [e["recipient"] for e in events])
    else:
        print("published", post(config, a.alias, a.cmd, a.target, a.body))


if __name__ == "__main__":
    main()
