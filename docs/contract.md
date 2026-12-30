# The area `conv`, version 1.0

What your assistant's program answers so that this plugin can show conversations. It is an area of
the command-bridge contract (its `docs/contract.md`, sections 8.2 and 9): the process, the request,
the envelope and the error kinds are described there. List `conv.list` and `conv.show` in
`describe.verbs` and `"conv": "1.0"` in `describe.areas`.

Ids are strings matching `[A-Za-z0-9_.-]{1,64}`. Times are ISO-8601 with an offset. All texts are
plain text or Markdown, never HTML.

## `conv.list`

`params`: `{"archived": bool, "limit": int}` (`limit` 1 to 200). Archived conversations are left
out unless `archived` is true. Answer:

```json
{"ok": true, "as_of": "2030-01-05T12:00:00+00:00", "conversations": [
  {"id": "c-17", "title": "Release checklist", "channel": "chat",
   "updated": "2030-01-05T11:58:00+00:00", "turns": 6, "snippet": "Any time.",
   "archived": false, "readonly": false, "last_role": "assistant"}]}
```

| Key | Meaning |
|---|---|
| `title` | one line, at most 200 characters; empty shows as "Untitled" |
| `channel` | where it takes place, your words, at most 30 characters |
| `updated` | time of the newest turn; a change is what makes "new replies" |
| `turns` | number of turns |
| `snippet` | the start of the newest turn, one line |
| `readonly` | the page offers no message box, and nothing is sent to it |
| `last_role` | optional: `"user"` or `"assistant"`, whose the newest turn is |

`last_role` keeps what the person wrote out of the feed: a conversation whose newest turn is the
person's gives no item. It also tells the plugin when the reply to a message is in. Without it,
the plugin waits for two more turns than before (the message and its reply). Either way, a
conversation waiting for the reply to a message sent from here gives no feed item, and the list is
read again once the reply is in.

## `conv.show`

`params`: `{"id", "limit", "before"?}`. The newest `limit` turns, or those before the turn
`before`, **oldest first**. Answer:

```json
{"ok": true, "as_of": "...", "conversation": {"id": "c-17", "...": "as in conv.list"},
 "turns": [{"id": "t-1", "ts": "2030-01-05T11:50:00+00:00", "role": "user",
            "text": "When is the next release?", "actions": []},
           {"id": "t-2", "ts": "2030-01-05T11:51:00+00:00", "role": "assistant",
            "text": "Thursday at **18:30**.",
            "actions": [{"name": "calendar.lookup", "status": "ok", "ms": 140, "text": ""}]}],
 "next": "t-1"}
```

`next` is the id to pass as `before` for older turns, `null` at the beginning. An unknown id is
`not_found`. `role` is `user`, `assistant` or `context` (material attached to a message; not shown
in the conversation). `actions` as in `ask`.

## How this plugin uses `ask`

- Always `detach: true`: accept the message and answer at once; the reply shows up in `conv.show`
  later. The page asks every 2 seconds while the conversation is open.
- `source` is `web` or `cli`.
- A new conversation is `new: true`; answer its `conversation` id.
- "Discuss with your assistant" adds one `context` item of `kind` `agent` with the label
  `host/key` and the agent's brief.
- Record the turns of an `ask` so that `conv.show` returns them: the person's `text` as a `user`
  turn (without the context items), your reply as an `assistant` turn.

## Linking agents to conversations

An agent your assistant starts from a conversation can be shown on it: start it with
`orberad new --origin <your-slug> --ref assistant-chat=<conversation id> ...`.
Your program must run outside any agent for that: core refuses `--origin` and `--ref` from inside one.
