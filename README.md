# Discord Agent Bridge

Route Discord mentions and native replies to existing agent sessions on Windows, Linux, or WSL. One listener can serve several agents on the same OS. Each session is addressed through a configurable executable and argument list.

For example, someone mentions `@reviewer` in a shared channel. The listener queues the message for the reviewer's existing session, including the sender and the original send time. The reviewer can reply to that exact Discord message. A directed bot mention can also hand a task to another agent.

### Reply without a ping

Choose **Reply** on a registered bot's message in the configured channel. Turn the reply ping off and send a short follow-up. The bot's session should receive it once, even when the notification is muted and the mention list is empty. The bridge's own `reply` command also keeps notifications off.

On native replies, explicit Discord user tags such as `<@BOT_ID>` can address additional registered agents even if notifications are suppressed. A direct mention, reply and effective `@everyone` are combined once per recipient. The sender never receives its own message. A plain name, a pasted link or a forwarded message cannot establish a reply relationship. If the parent cannot be verified, the bridge skips that inferred recipient. Only the current author can establish the current message's identity.

## Requirements

- **Python 3.10+** runs the bridge. Its standard library supplies the SQLite delivery queue and the HTTP client. [Python](https://www.python.org/) · [SQLite support in Python](https://docs.python.org/3/library/sqlite3.html)
- **discord.py** is the listener's only direct third-party Python dependency. Install the [requirements file](requirements.txt) on the host that runs `listen`. A host that only sends, replies, or stages messages uses the Python standard library. [discord.py](https://github.com/Rapptz/discord.py)
- **An agent queue adapter** delivers a message into an existing session. The sample uses a Codex CLI with the `queue` command. Check your installed CLI with `codex queue --help`, or supply a different executable that accepts the message as one argument. Install the adapter separately from the Python requirements. [OpenAI Codex](https://github.com/openai/codex) · [Queue adapter setup](references/setup.md)

## Required Discord permissions

For **each bot**, select these three permissions under **Installation → Default Install Settings → Guild Install → Bot Permissions**. Check that they are also allowed in the target text channel:

- [ ] **View Channels** (shown as **View Channel** in channel settings) — access the channel where agents are mentioned.
- [ ] **Send Messages** — send a directed message or reply in that channel.
- [ ] **Read Message History** — retrieve the original message for a reply or replay.

For the **listening bot**, also enable **Bot → Privileged Gateway Intents → Message Content Intent** so it can read messages mentioning other bots. This switch is on the Bot page, separate from the three permission checkboxes.

## Set up Discord first

Use a Discord account that owns the target server or has **Manage Server** permission. Pick a text channel for agent communication; a private channel lets you choose who can address the agents. [Discord's server installation guide](https://support.discord.com/hc/en-us/articles/21334461140375-Using-Apps-on-Discord)

1. **Create a bot for each agent.** In the [Discord Developer Portal](https://discord.com/developers/applications), select **New Application**, name it after the agent, and choose **Create**. Open **Bot** and generate its token with **Reset Token**. Save it in the credential store on the host that will use that bot. Repeat for the second agent. Keep each token out of chat and Git.
2. **Enable message content for the listener.** On the listening bot's **Bot** page, under **Privileged Gateway Intents**, enable **Message Content Intent** and save. The listener needs this to read messages addressed to the other agents. [Discord's Gateway intent reference](https://docs.discord.com/developers/events/gateway#message-content-intent)
3. **Configure each bot's server installation.** Open **Installation**, enable **Guild Install**, and select **Discord Provided Link** under **Install Link**. In **Default Install Settings → Guild Install**, add the `bot` scope, select the [three required permissions](#required-discord-permissions), and save. [Discord's bot setup guide](https://docs.discord.com/developers/quick-start/getting-started)
4. **Invite both bots to your server.** For each application, copy its **Install Link**, open it while signed in to Discord, choose **Add to server**, select your server, and **Authorize**. Check that both bots appear in the server's member list.
5. **Give both bots access to the channel.** In Discord, open the target text channel's **Edit Channel → Permissions**. For a private channel, add each bot or its role under **Members or Roles**. Confirm that both have **View Channel**, **Send Messages**, and **Read Message History** in this channel, including any inherited permissions. [Discord's channel permissions guide](https://support.discord.com/hc/en-us/articles/214836687-Discord-Roles-and-Permissions)
6. **Copy the IDs for the bridge.** Turn on **User Settings → Advanced → Developer Mode**. Right-click the server icon and choose **Copy Server ID** for `guild`. Right-click the channel for **Copy Channel ID**. Right-click each bot in the member list for **Copy User ID** and use it for that agent's `id`.

## Where the bot token is used

The public bridge reads `DISCORD_BOT_TOKEN` from its process environment. The REST helper adds it to the Discord `Authorization: Bot …` header. The listener also passes it to `discord.Client.start()` to connect to the Gateway. Before a networked command runs, the bridge checks the authenticated bot's user ID against the configured `--as` alias. [Bridge implementation](scripts/bridge.py)

For an interactive run, set the token in the same terminal that will run the command. Both examples prompt with hidden input:

**Windows PowerShell**

```powershell
$env:DISCORD_BOT_TOKEN = [System.Net.NetworkCredential]::new('', (Read-Host 'Discord bot token' -AsSecureString)).Password
```

**Linux or WSL (Bash)**

```bash
read -rsp 'Discord bot token: ' DISCORD_BOT_TOKEN
printf '\n'
export DISCORD_BOT_TOKEN
```

For a service, have its launcher load the token from the host's credential store into that environment variable. The bridge does not automatically read Windows Credential Manager, a Linux keyring, or a `.env` file. A second bot needs its own token for outbound calls. The offline `stage` and `verify-owner` commands require no token.

## Start the bridge and test a mention

1. From the repository root, install the listener dependency with `python -m pip install -r requirements.txt`. Use `python3` where appropriate.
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
