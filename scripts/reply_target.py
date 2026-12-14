"""Resolve one native reply in the configured channel, without inspecting quoted text."""
import asyncio
import re


def parent_id(message, guild, channel):
    ref = message.get("message_reference") or {}
    if (message.get("type") != 19 or message.get("message_snapshots")
            or message.get("guild_id", guild) != guild or message.get("channel_id") != channel
            or ref.get("type", 0) != 0 or ref.get("channel_id") != channel
            or ref.get("guild_id", guild) != guild):
        return None
    mid = ref.get("message_id")
    if isinstance(mid, str) and mid != message.get("id") and re.fullmatch(r"[0-9]{1,20}", mid):
        return mid
    return None


def reply_author(message, guild, channel):
    mid = parent_id(message, guild, channel)
    parent = message.get("referenced_message") or {}
    if (not mid or parent.get("id") != mid or parent.get("channel_id") != channel
            or parent.get("guild_id", guild) != guild or parent.get("webhook_id")):
        return None
    author = parent.get("author") or {}
    return author.get("id") if author.get("bot") is True else None


async def gateway_reference(message, guild, channel):
    """Adapt discord.py to the REST shape. Fetch only an unresolved same-channel parent."""
    ref = message.reference
    if (not ref or message.type.value != 19 or ref.type.value != 0 or message.message_snapshots
            or not message.guild or str(message.guild.id) != guild or str(message.channel.id) != channel
            or str(ref.channel_id) != channel or ref.guild_id not in (None, message.guild.id)
            or not ref.message_id or ref.message_id == message.id):
        return {}
    result = dict(type=19, message_reference=dict(channel_id=channel, message_id=str(ref.message_id)))
    parent = ref.resolved
    if parent is None:
        try:
            parent = await asyncio.wait_for(message.channel.fetch_message(ref.message_id), 4)
        except (OSError, asyncio.TimeoutError):
            return result
        except Exception as exc:
            # Optional Gateway dependencies aren't needed on send-only hosts.
            import aiohttp
            import discord
            if isinstance(exc, (discord.HTTPException, aiohttp.ClientError)):
                return result
            raise
    if (not getattr(parent, "author", None) or parent.id != ref.message_id
            or parent.channel.id != message.channel.id or not parent.guild or parent.guild.id != message.guild.id):
        return result
    result["referenced_message"] = dict(id=str(parent.id), channel_id=channel, guild_id=guild,
                    webhook_id=parent.webhook_id, author=dict(id=str(parent.author.id), bot=parent.author.bot))
    return result
