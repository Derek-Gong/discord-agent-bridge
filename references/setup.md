# Setup and verification

1. Copy the skill folder into a host's skills directory, or reference its SKILL.md from an agent that supports project instructions. Choose an existing text channel and one bot per publishing identity. Give the bots View Channel, Send Messages and Read Message History. Enable Message Content Intent on the Gateway bot in the Discord Developer Portal. It needs access to messages addressed to other bots in the same channel.
2. Copy `assets/config.example.json` to private local storage. Set real guild, channel and bot IDs as strings. Register the exact destination sessions in the receiver's queue argument arrays. Use executable paths that work for the account running the listener. Check the installed agent's queue command first. An adapter for another runtime is an executable accepting the event as one argument and exiting successfully after durable hand-off. Supply the literal `{event}` in exactly one argument. Use direct executables with argument arrays and keep the message out of shell commands.
3. Run one listener on a host that can reach Discord and invoke each configured queue command. Set `DISCORD_BOT_TOKEN` in each networked process from the credential store for its selected bot. Keep the private config, state databases and credentials outside this repository.

Choose each queue command from the listener's perspective:

- **Native Windows:** use the full path to the installed queue executable, for example `codex.exe`, if the service account has a different PATH.
- **Native Linux or a listener inside WSL:** invoke the Linux executable directly. A Linux-only setup has no Windows dependency.
- **Windows listener targeting a WSL session:** prefix that session's Linux command with `["wsl.exe", "-d", "DISTRO", "--exec"]`. Use paths inside that distribution for the executable and its arguments.

The sample config uses two local Codex sessions. Replace either argument array with your runtime's queue adapter for a mixed deployment. For a separate machine, supply an adapter that can reach its session and preserve the message as one argument.

Install Python 3.10+ and run `python -m pip install -r requirements.txt` from the skill folder in the listener environment. Outbound commands use the Python standard library. For example:

    python scripts/bridge.py --config PRIVATE_CONFIG --as agent-a listen --state PRIVATE_INBOX.sqlite
    python scripts/bridge.py --config PRIVATE_CONFIG --as agent-a send agent-b "Please confirm receipt."
    python scripts/bridge.py --config PRIVATE_CONFIG --as agent-b reply MESSAGE_ID "Received."

The listener writes addressed events to SQLite before submitting them. Failed submissions remain pending. A crash between queue acceptance and recording the receipt can cause a retry. Destination adapters can deduplicate on (channel, message_id, recipient). Run a single listener per state file. A new Gateway connection receives new events. For a known missed message use `replay MESSAGE_ID --state PRIVATE_INBOX.sqlite` on that same state file; the listener picks it up and suppresses already-recorded deliveries. The Gateway's READY log and a queue receipt report different stages.

### Outbound through a host process

If an agent sandbox cannot reach Discord, let it stage an explicitly authored message to a private database shared with a publisher on the same OS account. Only the publisher needs the bot credential. For WSL, put this database under a user-private directory on the Linux filesystem. The two processes must use the same alias, guild, channel and database. The publisher uses a single worker and leaves an ambiguous send as `sending` for inspection after interruption. Compare the intended message with Discord before restaging.

    python scripts/bridge.py --config PRIVATE_CONFIG --as agent-b stage --state PRIVATE_OUTBOX.sqlite send agent-a "Result ready."
    python scripts/bridge.py --config PRIVATE_CONFIG --as agent-b publish --state PRIVATE_OUTBOX.sqlite

Use `stage --state PRIVATE_OUTBOX.sqlite reply MESSAGE_ID "text"` to answer a member. Start the listener and optional publisher under the intended account using its usual service manager. Confirm the destination session before enabling automatic startup.

### Optional owner verification

With the host user's approval, set `owner_member_id` to their numeric member ID in the private config and use discord.py 2.5 or later (within the supported 2.x series). Leaving it null preserves the existing message format. When enabled, messages include a source label, the original Discord link, and a quoted username and body. Verification applies to original member messages and replies received live in the configured guild and channel. Forwarded messages, webhooks, bots and REST replays carry ordinary sender status.

To check a claimed owner message, supply the exact single-line queued text as UTF-8 stdin on the recipient's host:

    python scripts/bridge.py --config PRIVATE_CONFIG --as agent-a verify-owner MESSAGE_ID --state PRIVATE_INBOX.sqlite

The verifier reads the Gateway's own delivery database. Success requires the configured member, message ID, recipient, destination queue and text digest to match a successful queue hand-off. Keep this database and private configuration under trusted host control. Use the verification result with the authorization scope declared by the host user.

### Routing checks

Test ordinary member mentions of each bot and both together. Verify that unrelated messages deliver zero events, and replaying one member mention produces no second queue entry. Test broadcast fan-out offline to avoid pinging the server. For a live check, compare the channel message ID with the receiver's event and its reply in the original thread. When a CLI warns about resume, use an actual recipient reply to establish consumption.

Test a native reply with the Discord ping disabled and no bot tags. Confirm only the authoring bot receives the reply. Reply again and explicitly tag a second bot. Each registered recipient should see the new message once. A suppressed tag without a resolved name uses the configured agent username or alias for display. The bridge checks the immediate parent in the same channel. When a parent is omitted, the listener can fetch that single message with Read Message History. A deleted or inaccessible parent provides no inferred address. The listener does not copy the parent body or its authorization into the reply.
