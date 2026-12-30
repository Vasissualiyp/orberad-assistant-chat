"""The shapes and the checks of text: what comes from the assistant, a source or a request."""

from __future__ import annotations

import logging
import math
import re
import time
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any

from agentctl_core.kernel import text as core_text

log = logging.getLogger("actl.assistant-chat")

CONV_RE = re.compile(r"^[A-Za-z0-9_.-]{1,64}$")
TURN_RE = CONV_RE
REF_RE = re.compile(r"^[A-Za-z0-9_.-]{1,64}/[A-Za-z0-9_.-]{1,120}$")
ROUTE_RE = re.compile(r"^[A-Za-z0-9/_.:-]{1,200}$")
TEXT_MAX = 20_000
REPLY_MAX = 100_000
TONES = ("info", "warn", "error")
ERROR_KINDS = (
    "bad_request",
    "not_found",
    "not_configured",
    "unavailable",
    "unsupported",
    "refused",
)
# control characters (but newline and tab), lone surrogates and the marks that reorder text
_CONTROL = re.compile("[\x00-\x08\x0b-\x1f\x7f-\x9f\ud800-\udfff\u202a-\u202e\u2066-\u2069]")


class ChatError(Exception):
    def __init__(self, kind: str, message: str) -> None:
        super().__init__(message)
        self.kind, self.message = kind, message


def plain(value: Any, n: int) -> str:
    """Text without control characters except newline and tab, cut to n."""
    if not isinstance(value, str):
        return ""
    return _CONTROL.sub("", value.replace("\r\n", "\n").replace("\r", "\n"))[:n]


def one_line(value: Any, n: int) -> str:
    return core_text.one_line(plain(value, n * 4), n)


def conv_id(value: Any) -> str:
    if not isinstance(value, str) or not CONV_RE.fullmatch(value) or value in (".", ".."):
        raise ChatError("bad_request", "bad conversation id")
    return value


def message(value: Any) -> str:
    """What a person wrote, ready to send."""
    if not isinstance(value, str):
        raise ChatError("bad_request", "nothing to send")
    if len(value) > TEXT_MAX * 2:
        raise ChatError("bad_request", f"a message is limited to {TEXT_MAX} characters")
    found = plain(value, TEXT_MAX * 2).strip()
    if not found:
        raise ChatError("bad_request", "nothing to send")
    if len(found) > TEXT_MAX:
        raise ChatError("bad_request", f"a message is limited to {TEXT_MAX} characters")
    return found


def epoch(value: Any) -> float | None:
    """An ISO time as epoch seconds, or None."""
    if not isinstance(value, str) or not value:
        return None
    try:
        found = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None
    if found.tzinfo is None:
        found = found.replace(tzinfo=UTC)
    try:
        return found.timestamp()
    except (OverflowError, OSError, ValueError):
        return None


def parse_time(value: Any, now: float | None = None) -> float | None:
    """ISO, epoch seconds or relative ('90s', '15m', '2h', '1d', '1w' = that long ago), as epoch
    seconds; None for empty."""
    if value in (None, ""):
        return None
    now = time.time() if now is None else now
    text = str(value).strip().lower()
    found = re.fullmatch(r"(\d{1,7}(?:\.\d+)?)([smhdw])", text)
    if found:
        unit = {"s": 1, "m": 60, "h": 3600, "d": 86400, "w": 604800}[found[2]]
        return now - float(found[1]) * unit
    if re.fullmatch(r"\d{1,11}(?:\.\d+)?", text):
        return float(text)
    ts = epoch(str(value).strip())
    if ts is None or not math.isfinite(ts):
        raise ChatError(
            "bad_request", "since: an ISO time, epoch seconds or an age like 90m, 2h, 1d"
        )
    return ts


@dataclass(frozen=True)
class Conversation:
    id: str
    title: str = ""
    channel: str = ""
    updated: str = ""
    turns: int = 0
    snippet: str = ""
    archived: bool = False
    readonly: bool = False
    last_role: str = ""  # "user" or "assistant" when the source says whose the last turn is


@dataclass(frozen=True)
class Action:
    name: str
    status: str = "ok"
    ms: int | None = None
    text: str = ""


@dataclass(frozen=True)
class ChatTurn:
    id: str
    ts: str
    role: str  # "user" | "assistant" | "context"
    text: str
    actions: tuple[Action, ...] = ()


def _whole(value: Any) -> int | None:
    ok = isinstance(value, int) and not isinstance(value, bool) and 0 <= value < 10**9
    return value if ok else None


def conversation_from(row: Any) -> Conversation | None:
    """Tolerant: a row without a usable id is dropped."""
    if not isinstance(row, Mapping):
        return None
    cid = row.get("id")
    if not isinstance(cid, str) or not CONV_RE.fullmatch(cid) or cid in (".", ".."):
        return None
    return Conversation(
        id=cid,
        title=one_line(row.get("title"), 200),
        channel=one_line(row.get("channel"), 30),
        updated=one_line(row.get("updated"), 40),
        turns=_whole(row.get("turns")) or 0,
        snippet=one_line(row.get("snippet"), 200),
        archived=row.get("archived") is True,
        readonly=row.get("readonly") is True,
        last_role=row["last_role"] if row.get("last_role") in ("user", "assistant") else "",
    )


def _action(row: Any) -> Action | None:
    if not isinstance(row, Mapping) or not (name := one_line(row.get("name"), 60)):
        return None
    status = row.get("status")
    return Action(
        name,
        status if status in ("ok", "error", "skipped") else "ok",
        _whole(row.get("ms")),
        one_line(row.get("text"), 200),
    )


def turn_from(row: Any) -> ChatTurn | None:
    if not isinstance(row, Mapping):
        return None
    tid = row.get("id")
    if not isinstance(tid, str) or not tid or len(tid) > 80:
        return None
    role = row.get("role")
    actions = row.get("actions")
    found = (_action(a) for a in (actions if isinstance(actions, list) else [])[:20])
    return ChatTurn(
        id=plain(tid, 80),
        ts=one_line(row.get("ts"), 40),
        role=role if role in ("user", "assistant", "context") else "assistant",
        text=plain(row.get("text"), REPLY_MAX),
        actions=tuple(a for a in found if a),
    )


@dataclass(frozen=True)
class FeedItem:
    id: str
    ts: str
    title: str
    tone: str = "info"
    text: str = ""
    ref: str | None = None
    route: str | None = None
    src: str = ""  # filled by the feed
    seen: bool = False  # filled by the feed


def route_ok(value: str) -> bool:
    """A route inside the app: no leading slash, no dot segments."""
    if not ROUTE_RE.fullmatch(value) or value.startswith("/"):
        return False
    return not any(part in (".", "..") for part in value.split("/"))


def item_from(row: Any, src: str) -> FeedItem | None:
    """A source's item, checked and capped; None when it cannot be used."""
    if not isinstance(row, Mapping):
        return None
    ident, ts = row.get("id"), row.get("ts")
    title = one_line(row.get("title"), 120)
    if not (isinstance(ident, str) and 0 < len(ident) <= 200 and ident == plain(ident, 200)):
        return None
    if not title or epoch(ts) is None:
        return None
    tone, ref, route = row.get("tone"), row.get("ref"), row.get("route")
    return FeedItem(
        id=ident,
        ts=ts,
        title=title,
        tone=tone if tone in TONES else "info",
        text=plain(row.get("text"), 500).strip(),
        ref=ref if isinstance(ref, str) and REF_RE.fullmatch(ref) else None,
        route=route if isinstance(route, str) and route_ok(route) else None,
        src=src,
    )
