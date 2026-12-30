"""The point `assistant-chat.feed_sources` and the two sources this plugin has itself."""

from __future__ import annotations

import logging
import re
from collections.abc import Callable
from typing import Any, Protocol

from .model import epoch

log = logging.getLogger("actl.assistant-chat")

POINT = "assistant-chat.feed_sources"
ID_RE = re.compile(r"^[a-z][a-z0-9-]{0,39}$")


class FeedSource(Protocol):
    id: str  # its items get src = id
    label: str  # shown on the filter chip, at most 30 characters

    def items(self, since: float, limit: int) -> list[dict]:
        """Newest first, at most `limit`: id, ts, title, tone?, text?, ref?, route?. Answer from
        caches within 3 s; what raises or is late is left out of the answer."""
        ...


def validate(item: Any, owner: str) -> None:
    from agentctl_core.kernel.errors import PointError

    ident, label = getattr(item, "id", None), getattr(item, "label", None)
    if not (isinstance(ident, str) and ID_RE.fullmatch(ident)):
        raise PointError(f"{owner}: a feed source needs an id like {ID_RE.pattern}")
    if not (isinstance(label, str) and 0 < len(label) <= 30):
        raise PointError(f"{owner}: feed source {ident} needs a label of at most 30 characters")
    if not callable(getattr(item, "items", None)):
        raise PointError(f"{owner}: feed source {ident} needs items(since, limit)")


class NoticesSource:
    """Items posted with `actl assistant-chat notice`."""

    id = "notices"
    label = "Notices"

    def __init__(self, notices: Any, enabled: Callable[[], bool]) -> None:
        self._notices, self._enabled = notices, enabled

    def items(self, since: float, limit: int) -> list[dict]:
        return self._notices.items(since, limit) if self._enabled() else []


class RepliesSource:
    """Conversations with something new, from the list the bridge still holds: the feed starts
    no program."""

    id = "assistant"
    label = "Assistant"

    def __init__(
        self,
        bridge: Any,
        enabled: Callable[[], bool],
        waiting: Callable[[], frozenset[str]] = frozenset,
    ) -> None:
        self._bridge, self._enabled, self._waiting = bridge, enabled, waiting

    def items(self, since: float, limit: int) -> list[dict]:
        if not self._enabled():
            return []
        found = []
        waiting = self._waiting()
        for row in self._bridge.cached_list():
            ts = epoch(row.updated)
            if ts is None or ts < since or row.archived:
                continue
            # what the person wrote is never news: only a reply is
            if row.last_role == "user" or row.id in waiting:
                continue
            found.append(
                {
                    "id": f"{self.id}:{row.id}:{row.updated}",
                    "ts": row.updated,
                    "title": f"New in {row.title or 'an untitled conversation'}",
                    "text": row.snippet,
                    "route": f"x/assistant/{row.id}",
                }
            )
        found.sort(key=lambda item: epoch(item["ts"]) or 0, reverse=True)
        return found[:limit]
