# orberad-assistant-chat

<img src="docs/orberad.svg" align="right" width="72" alt="The logo of Orberad">

A plugin of [Orberad](https://github.com/Vasissualiyp/orberad): talk with your own assistant in Orberad,
ask it about an agent, and see one feed of what happened outside your agents.

![The Assistant page: the list of conversations and one of them open](docs/screenshots/page.png)

## What it does

- The **Assistant** page (`g e`) lists your conversations, newest first, with the agents linked to
  each. Open one to read it and write to it, or start a new one. Replies are fetched while the
  conversation is open and the tab is visible. After a message, the server watches for the reply
  (up to 5 minutes) and then updates the list and Updates on every device.
- **Discuss with your assistant**, in an agent's menu: your question goes with the agent's brief
  (task, state, last prompt and output), without secrets.
- The **Updates** tab is one feed: new replies (never your own words), notices you or your
  assistant post from the command line, and what other plugins add (the schedules plugin adds its
  failed runs). What you have seen on one device counts as seen on all of them.
- Command line: `orberad assistant-chat` (`ls [--archived]`, `show ID [-n 40]`, `say ID TEXT|-`,
  `new TEXT|-`, `feed [--since 1d] [--src S]`, `feed seen --all|ID...`,
  `notice --title T [--text TEXT|-] [--tone info|warn|error] [--ref HOST/KEY] [--route ROUTE]`,
  each with `--json`).

Keys on the page: `j` / `k` move, `Enter` opens, `n` new conversation, `u` updates, `c`
conversations, `i` write, `Esc` leaves the message box, `r` loads again. `Ctrl+Enter` sends.

<p>
  <img src="docs/screenshots/updates.png" width="40%" alt="The Updates tab with two notices and a new reply">
  <img src="docs/screenshots/phone.png" width="40%" alt="Updates on a phone">
</p>

The pictures show made-up data and a stand-in assistant.

## What you need

- Orberad 1.13 or newer (below 2).
- For conversations: the plugin [command-bridge](https://github.com/Vasissualiyp/orberad-command-bridge), set up with a
  program of yours that answers `ask` and the area `conv` ([docs/contract.md](docs/contract.md)). With `ask` alone you
  can send but not read; with neither, or without the bridge, the Updates tab still works. "Your assistant" means that
  program: this plugin brings none.

## Install

1. Install [Orberad](https://github.com/Vasissualiyp/orberad).
2. Add the bridge, then this plugin:

   ```sh
   orberad plugin add https://github.com/Vasissualiyp/orberad-command-bridge
   orberad plugin add https://github.com/Vasissualiyp/orberad-assistant-chat
   ```

3. Name your program in `~/.config/orberad/config.toml`:

   ```toml
   [plugins.command-bridge]
   command = ["my-assistant"]
   ```

4. Restart the web server with `orberad web restart`. `orberad command-bridge check` says whether your program answers.
5. Open the web page and press `g` then `e`: the Assistant page lists your conversations.

**From a checkout** instead of `orberad plugin add`, name the directories in `config.toml`, then restart:

```toml
[plugins]
paths = ["/home/alice/src/orberad-command-bridge", "/home/alice/src/orberad-assistant-chat"]
```

**Update, switch off, remove:**

```sh
orberad plugin update assistant-chat
orberad plugin disable assistant-chat       # and: orberad plugin enable assistant-chat
orberad plugin remove assistant-chat        # keeps its settings and state; --purge deletes them
orberad web restart                # after any of these
```

A directory named in `paths` cannot be removed with `remove`: take it out of the file. See
[Plugins](https://github.com/Vasissualiyp/orberad/blob/main/docs/plugins.md).

## A first example

1. Press `g e`, then **New conversation** (or `n`), write a question and press `Ctrl+Enter`.
2. In the menu of an agent, choose **Discuss with your assistant** to ask about that agent.
3. Post a notice from a terminal and look at **Updates** (`u`):

```sh
orberad assistant-chat notice --title "Nightly tests failed" --text "Look at the log before the release." --tone warn
```

## Settings

Both are on the Settings page or under `[plugins.assistant-chat]`, and count from the next start.

| Setting | Default | Meaning |
|---|---|---|
| `replies_in_feed` | `true` | New replies of your assistant show in Updates |
| `notices` | `true` | Accept notices posted with `orberad assistant-chat notice` |

## Privacy and security

- Conversations and the feed are personal: every route needs an owner device; a viewer device sees
  nothing.
- Writing to your assistant takes a click or a key press on an owner device (or a command you type
  outside any agent), at most 12 messages a minute per device.
- Agents get nothing from this plugin: it has no fleet tool, and `orberad assistant-chat` is refused
  inside an agent, `notice` included. An agent that runs as your own user could still run your
  assistant's program; these rules protect against steered tools and mistakes, they are not a
  sandbox.
- "Discuss" sends the brief of that one agent, redacted, capped at 6000 characters and marked as
  data. Nothing else of the agent leaves.
- Texts of the assistant are other people's words. Its replies are drawn by core's Markdown
  renderer, which escapes everything first and loads no picture from outside; all other texts are
  plain text.
- Notices are redacted and capped. The text of messages and notices never goes into logs, events
  or the audit log, which keeps the number of characters.
- Notices and what you have seen are stored in Orberad's state directory. The command-bridge
  plugin caches your assistant's answers on this machine (its README says where). Unsent text of a
  conversation stays in your browser.

## Limits / not verified yet

- The tests talk to a stand-in program. No real assistant has been connected.
- Replies are fetched while a conversation is open; after a message the server watches for up to 5 minutes.

## For other plugins

The feed takes sources through the point `assistant-chat.feed_sources`
([docs/feed-sources.md](docs/feed-sources.md)). The services `assistant-chat.conversations` 1.0
and `assistant-chat.feed` 1.0 are described there too. Agents tagged
`Card.refs["assistant-chat"] = "<conversation id>"` are shown on that conversation.
`orberad_assistant_chat.testing` has made-up data, a fake area for the bridge's fake program and an
in-process stand-in (`orberad_assistant_chat.testing.standin:STANDIN`).

## Development

```
python -m venv .venv && . .venv/bin/activate
pip install -e '../orberad[dev]' 'playwright==1.64.0' && playwright install chromium
git clone https://github.com/Vasissualiyp/orberad-command-bridge ../orberad-command-bridge
git clone https://github.com/Vasissualiyp/orberad-schedules ../orberad-schedules
python -m pytest            # everything, browser tests included
scripts/check fast          # ruff, eslint, prettier, unit and node tests
scripts/check e2e
orberad plugin check .
```

Without the checkouts beside this one (or `ORBERAD_BRIDGE`, `ORBERAD_SCHEDULES`), the tests that need
those plugins are skipped and say so. `scripts/check fast` needs `node` and `npm`.

## Licence

AGPL-3.0-or-later. See [LICENSE](LICENSE).
