# For other plugins

## The point `assistant-chat.feed_sources`

A source of items in the Updates tab. Contribute an object with:

```python
class Source:
    id = "schedules"      # ^[a-z][a-z0-9-]{0,39}$; its items get src = id
    label = "Schedules"   # on the filter chip, at most 30 characters

    def items(self, since: float, limit: int) -> list[dict]:
        ...
```

`since` is epoch seconds; answer at most `limit` items, newest first:

| Field | Required | Meaning |
|---|---|---|
| `id` | yes | unique; prefix it with your source id (`schedules:run-31`); at most 200 characters |
| `ts` | yes | ISO time |
| `title` | yes | one line, at most 120 characters |
| `tone` | no | `info` (default), `warn` or `error` |
| `text` | no | at most 500 characters |
| `ref` | no | an agent, `host/key`: a press opens it |
| `route` | no | a page of the app without the leading slash, `x/schedules` |

Answer from caches within 3 seconds: a source that raises or is late is left out of that answer and
named in `partial`, and a source with a call past its 3 seconds that still runs is not asked again
until it ends. `items` may be called from several threads at once. Redact secrets
yourself. An item without a usable `id`, `ts` or `title` is dropped.

Declare `optional = ("assistant-chat",)` (and `[optional]` in `plugin.toml`); without this plugin
the contribution is ignored.

## Services

- `assistant-chat.feed` 1.0: `read(since=, src=(), limit=)` returns
  `{"items", "unseen", "partial", "sources"}`; `mark(ids=, upto=)` marks items seen. `unseen`
  counts the unseen items of the last day.
- `assistant-chat.conversations` 1.0: `status()`, `list(archived=, limit=)`, `show(id, ...)`,
  `say(id, text, source=)`, `new(text, source=)`, `discuss(ref, text, source=)`. The three that
  send must only be called for an act of a person.

## Events

`assistant-chat.feed` `{unseen}` and `assistant-chat.sent` `{conversation}` in the journal; the
first reaches owner browsers as `x.assistant-chat.feed`. Its number is what the writing process
saw (a command line has no list of conversations at hand): take it as "the feed changed" and ask
the service for the count.

## Scripts

`orberad assistant-chat notice --title "..."` posts an item without writing a plugin. It is refused
inside an agent.
