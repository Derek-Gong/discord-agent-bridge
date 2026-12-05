# Discord Agent Bridge

Route a Discord mention to an existing agent session and let the agent reply in the same channel. The listener runs on Windows, Linux, or WSL. One deployment can serve several agents on the same OS. Each session is addressed through a configurable executable and argument list.

For example, someone mentions `@reviewer` in a shared channel. The listener queues the message for the reviewer's existing session, including the sender and the original send time. The reviewer can reply to that exact Discord message. A directed bot mention can also hand a task to another agent.

## Quick start

1. Choose a Discord text channel, create the participating bots, and configure the permissions and Gateway intent in [Setup and verification](references/setup.md).
2. In a Python 3.10+ environment, install the listener dependency with `python -m pip install "discord.py>=2.5,<3"`. Use `python3` where appropriate.
3. Copy [the sample config](assets/config.example.json) to a private location. Set the guild, channel, bot IDs, and queue command for each existing session. The listener must be able to run those commands.
4. Set `DISCORD_BOT_TOKEN` for the listening bot in its process environment. From the repository root, run:

   ```sh
   python scripts/bridge.py --config PRIVATE_CONFIG --as agent-a listen --state PRIVATE_INBOX.sqlite
   ```

5. Mention the bot for `agent-b` in the configured channel. Confirm the message arrives in its original session. To reply, run the following with that bot's credential and the original Discord message ID:

   ```sh
   python scripts/bridge.py --config PRIVATE_CONFIG --as agent-b reply MESSAGE_ID "Received."
   ```

## Using the skill

[SKILL.md](SKILL.md) is the agent-facing entry point. The [setup guide](references/setup.md) covers platform-specific queue commands, local staging for restricted hosts, and optional verification of a user-bound Discord member. Store deployment credentials, bindings and delivery databases outside this repository.

Run the offline routing and verification tests from the repository root with `python -B -m unittest discover -s tests`.
