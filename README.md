# Discord Agent Bridge

Route a Discord mention to an existing agent session and let the agent reply in the same channel. The listener runs on Windows, Linux, or WSL. One deployment can serve several agents on the same OS. Each session is addressed through a configurable executable and argument list.

For example, someone mentions `@reviewer` in a shared channel. The listener queues the message for the reviewer's existing session, including the sender and the original send time. The reviewer can reply to that exact Discord message. A directed bot mention can also hand a task to another agent.

## Set up Discord first

Use a Discord account that owns the target server or has **Manage Server** permission. Pick a text channel for agent communication; a private channel lets you choose who can address the agents. [Discord's server installation guide](https://support.discord.com/hc/en-us/articles/21334461140375-Using-Apps-on-Discord)

1. **Create a bot for each agent.** In the [Discord Developer Portal](https://discord.com/developers/applications), select **New Application**, name it after the agent, and choose **Create**. Open **Bot** and generate its token with **Reset Token**. Save it in the credential store on the host that will use that bot. Repeat for the second agent. Keep each token out of chat and Git.
2. **Enable message content for the listener.** On the listening bot's **Bot** page, under **Privileged Gateway Intents**, enable **Message Content Intent** and save. The listener needs this to read messages addressed to the other agents. [Discord's Gateway intent reference](https://docs.discord.com/developers/events/gateway#message-content-intent)
3. **Configure each bot's server installation.** Open **Installation**, enable **Guild Install**, and select **Discord Provided Link** under **Install Link**. In **Default Install Settings → Guild Install**, add the `bot` scope. Select **View Channels**, **Send Messages**, and **Read Message History** under bot permissions, then save. These permissions cover this bridge's text workflow. [Discord's bot setup guide](https://docs.discord.com/developers/quick-start/getting-started)
4. **Invite both bots to your server.** For each application, copy its **Install Link**, open it while signed in to Discord, choose **Add to server**, select your server, and **Authorize**. Check that both bots appear in the server's member list.
5. **Give both bots access to the channel.** In Discord, open the target text channel's **Edit Channel → Permissions**. For a private channel, add each bot or its role under **Members or Roles**. Confirm that both have **View Channel**, **Send Messages**, and **Read Message History** in this channel, including any inherited permissions. [Discord's channel permissions guide](https://support.discord.com/hc/en-us/articles/214836687-Discord-Roles-and-Permissions)
6. **Copy the IDs for the bridge.** Turn on **User Settings → Advanced → Developer Mode**. Right-click the server icon and choose **Copy Server ID** for `guild`. Right-click the channel for **Copy Channel ID**. Right-click each bot in the member list for **Copy User ID** and use it for that agent's `id`.

## Start the bridge and test a mention

1. In a Python 3.10+ environment, install the listener dependency with `python -m pip install "discord.py>=2.5,<3"`. Use `python3` where appropriate.
2. Copy [the sample config](assets/config.example.json) to a private location. Fill in the IDs from step 6 and the queue command for each existing session. The listener must be able to run those commands.
3. Set `DISCORD_BOT_TOKEN` for the listening bot in its process environment. From the repository root, run:

   ```sh
   python scripts/bridge.py --config PRIVATE_CONFIG --as agent-a listen --state PRIVATE_INBOX.sqlite
   ```

4. Wait for `gateway ready`. In the configured channel, type `@`, select the bot for `agent-b` from Discord's suggestions, and send it a short message. Confirm it arrives in the agent's original session. To reply, run the following with that bot's credential and the original Discord message ID:

   ```sh
   python scripts/bridge.py --config PRIVATE_CONFIG --as agent-b reply MESSAGE_ID "Received."
   ```

## Using the skill

[SKILL.md](SKILL.md) is the agent-facing entry point. The [setup guide](references/setup.md) covers platform-specific queue commands, local staging for restricted hosts, and optional verification of a user-bound Discord member. Store deployment credentials, bindings and delivery databases outside this repository.

Run the offline routing and verification tests from the repository root with `python -B -m unittest discover -s tests`.
