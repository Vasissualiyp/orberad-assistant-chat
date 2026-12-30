"""The area `conv` of a made-up assistant: the conversations of data.py plus what `ask` was told.

As an area module of the bridge's fake program it reads the messages from the fake's call log
(`ask` is built into that program and keeps no turns), numbering new conversations as the program
does. The stand-in passes its own list of messages. Standard library only."""

from __future__ import annotations

import fcntl
import json
import os
import tempfile
import time
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import UTC, datetime
from pathlib import Path

from . import data

VERBS = {"list": {"ttl": 30}, "show": {"ttl": 10}}
NOW_ENV = "ORBERAD_ASSISTANT_CHAT_FAKE_NOW"  # "real": the made-up times stand around the present
REPLY_ENV = "ORBERAD_ASSISTANT_CHAT_FAKE_REPLY_S"  # how long a reply takes, default 1
KEPT = "conv.json"


class FakeError(Exception):
    def __init__(self, kind: str, message: str = "") -> None:
        super().__init__(message or kind)
        self.kind = kind


def _epoch(value: str) -> float:
    return datetime.fromisoformat(value).timestamp()


def _iso(ts: float) -> str:
    return datetime.fromtimestamp(ts, UTC).isoformat(timespec="seconds")


class Clock:
    """What the fake remembers between calls: when each message was first seen, and how far the
    made-up times are moved."""

    def __init__(self, state: Path) -> None:
        state.mkdir(parents=True, exist_ok=True)
        self._path = state / KEPT
        with self._alone():
            if "shift" not in self.kept:
                real = os.environ.get(NOW_ENV) == "real"
                self.kept["shift"] = time.time() - _epoch(data.NOW) if real else 0.0
                self.kept["seen"] = {}
                self.save()

    @contextmanager
    def _alone(self) -> Iterator[None]:
        """Calls run at once, in threads and in processes: what another one kept is read again
        before this one writes, so that no time is lost or set twice."""
        with open(self._path.with_suffix(".lock"), "a", encoding="utf-8") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX)
            try:
                self.kept = json.loads(self._path.read_text("utf-8"))
            except (OSError, ValueError):
                self.kept = {}
            yield

    def save(self) -> None:
        # a name of its own: the stand-in answers in several threads at once
        handle, temporary = tempfile.mkstemp(dir=self._path.parent, prefix=f".{KEPT}.")
        with os.fdopen(handle, "w", encoding="utf-8") as out:
            json.dump(self.kept, out)
        os.replace(temporary, self._path)

    def moved(self, value: str) -> str:
        return _iso(_epoch(value) + self.kept["shift"])

    def as_of(self) -> str:
        return self.moved(data.NOW)

    def seen(self, key: str) -> float:
        if key not in self.kept["seen"]:
            with self._alone():
                if key not in self.kept["seen"]:
                    self.kept["seen"][key] = time.time()
                    self.save()
        return self.kept["seen"][key]


def log_asks(log: str) -> list[dict]:
    """The `ask` calls of the fake program's log: [{"id", "params"}]."""
    try:
        # without the last piece: a line another process is still writing has no newline yet
        lines = Path(log).read_text("utf-8").split("\n")[:-1]
    except OSError:
        return []
    out = []
    for line in lines:
        entry = json.loads(line)
        if entry.get("verb") == "ask":
            out.append({"id": entry["request"]["id"], "params": entry["request"]["params"]})
    return out


def build(asks: list[dict], clock: Clock) -> list[dict]:
    """Conversations with their turns: the made-up ones, then every message in order."""
    found = {}
    for row in data.CONVERSATIONS:
        turns = [{**t, "ts": clock.moved(t["ts"])} for t in data.TURNS[row["id"]]]
        found[row["id"]] = {**row, "turns": turns}
    delay = float(os.environ.get(REPLY_ENV, "1"))
    created = 0
    for number, ask in enumerate(asks):
        params = ask["params"]
        cid = None if params.get("new") else params.get("conversation")
        if not cid:
            created += 1
            cid = f"c-{created}"
        text = str(params.get("text", ""))
        conv = found.setdefault(
            cid,
            {
                "id": cid,
                "title": text.split("\n", maxsplit=1)[0][:60],
                "channel": "chat",
                "turns": [],
            },
        )
        seen = clock.seen(ask["id"])
        # times stay after the made-up ones also when those are in the future
        base = max([seen] + [_epoch(t["ts"]) + 1 for t in conv["turns"] if t["role"] != "context"])
        conv["turns"].append(
            {"id": f"a-{number}", "ts": _iso(base), "role": "user", "text": text, "actions": []}
        )
        if time.time() - seen >= delay:
            conv["turns"].append(
                {
                    "id": f"r-{number}",
                    "ts": _iso(base + 1),
                    "role": "assistant",
                    "text": f"echo: {text}",
                    "actions": [],
                }
            )
    return list(found.values())


def _summary(conv: dict) -> dict:
    turns = [t for t in conv["turns"] if t["role"] != "context"]
    last = turns[-1] if turns else {"ts": "", "text": "", "role": ""}
    return {
        "id": conv["id"],
        "title": conv["title"],
        "channel": conv["channel"],
        "updated": last["ts"],
        "turns": len(turns),
        "snippet": " ".join(last["text"].split())[:200],
        "archived": conv.get("archived", False),
        "readonly": conv.get("readonly", False),
        "last_role": last["role"],
    }


def answer(verb: str, params: dict, asks: list[dict], state: Path) -> dict:
    clock = Clock(state)
    conversations = build(asks, clock)
    if verb == "list":
        rows = [_summary(c) for c in conversations]
        rows = [r for r in rows if params.get("archived") or not r["archived"]]
        rows.sort(key=lambda r: r["updated"], reverse=True)
        return {
            "ok": True,
            "as_of": clock.as_of(),
            "conversations": rows[: params.get("limit", 100)],
        }
    conv = next((c for c in conversations if c["id"] == params.get("id")), None)
    if conv is None:
        raise FakeError("not_found", "no such conversation")
    turns = conv["turns"]
    if before := params.get("before"):
        turns = turns[: next((i for i, t in enumerate(turns) if t["id"] == before), 0)]
    shown = turns[-params.get("limit", 40) :]
    return {
        "ok": True,
        "as_of": clock.as_of(),
        "conversation": _summary(conv),
        "turns": shown,
        "next": shown[0]["id"] if len(turns) > len(shown) else None,
    }


def handle(verb: str, request: dict, upload: bytes | None) -> dict:
    """The entry of the bridge's fake program."""
    asks = log_asks(os.environ.get("ORBERAD_FAKE_BRIDGE_LOG", ""))
    state = Path(os.environ["ORBERAD_FAKE_BRIDGE_STATE"])
    return answer(verb, request.get("params") or {}, asks, state)
