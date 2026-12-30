"""The feed: what happened outside the agents, from contributed sources, with one seen state for
all devices.

Notices: store `notices`, 14 days and at most 500. Seen ledger: store `seen`
{last_seen_ts, ids (at most 500)}. Titles and texts are redacted and capped; they never reach
logs, journal events or live frames, which carry the number of unseen items only."""

from __future__ import annotations

import logging
import secrets
import threading
import time
from collections.abc import Callable, Sequence
from dataclasses import asdict, replace
from typing import Any

from agentctl_core.kernel import redact

from .feedsources import ID_RE, FeedSource
from .model import REF_RE, TONES, ChatError, FeedItem, epoch, item_from, one_line, plain, route_ok

log = logging.getLogger("actl.assistant-chat")

RETENTION_S = 14 * 86400
NOTICES_MAX = 500
SEEN_IDS = 500
SOURCE_TIMEOUT_S = 3.0
UNSEEN_WINDOW_S = 86400
READ_MAX = 500
ID_MAX = 200


def iso(ts: float) -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(ts))


class Notices:
    def __init__(self, store: Callable[[], Any], clock: Any) -> None:
        self._store, self._clock = store, clock

    def put(
        self,
        *,
        title: str,
        text: str = "",
        tone: str = "info",
        ref: str | None = None,
        route: str | None = None,
    ) -> FeedItem:
        if tone not in TONES:
            raise ChatError("bad_request", f"tone: one of {', '.join(TONES)}")
        if ref is not None and not REF_RE.fullmatch(ref):
            raise ChatError("bad_request", "ref: an agent reference host/key")
        if route is not None and not route_ok(route):
            raise ChatError("bad_request", "route: a path of the app, for example x/schedules")
        # redact before cutting: a cut secret would no longer look like one
        title = one_line(redact.text(plain(title, 2000)), 120)
        if not title:
            raise ChatError("bad_request", "a notice needs a title")
        text = plain(redact.text(plain(text, 20_000)), 500).strip()
        now = self._clock.now()
        stamp = time.strftime("%Y%m%dT%H%M%S", time.gmtime(now))
        item = FeedItem(
            f"notices:{stamp}-{secrets.token_hex(2)}", iso(now), title, tone, text, ref, route
        )
        row = {k: v for k, v in asdict(item).items() if k not in ("src", "seen")}

        def add(data: dict) -> dict:
            kept = self._kept(data, now)
            data["items"] = [*kept, row][-NOTICES_MAX:]
            return data

        self._store().update(add)
        return item

    def _kept(self, data: dict, now: float) -> list[dict]:
        rows = data.get("items")
        return [
            r
            for r in (rows if isinstance(rows, list) else [])
            if isinstance(r, dict) and (epoch(r.get("ts")) or 0) >= now - RETENTION_S
        ]

    def items(self, since: float, limit: int) -> list[dict]:
        rows = self._kept(self._store().read(), self._clock.now())
        found = [r for r in reversed(rows) if (epoch(r.get("ts")) or 0) >= since]
        return found[:limit]


class Ledger:
    def __init__(self, store: Callable[[], Any]) -> None:
        self._store = store

    def read(self) -> tuple[float, set[str]]:
        data = self._store().read()
        last, ids = data.get("last_seen_ts"), data.get("ids")
        return (
            float(last) if isinstance(last, (int, float)) else 0.0,
            {i for i in ids if isinstance(i, str)} if isinstance(ids, list) else set(),
        )

    def seen(
        self, *, ids: Sequence[str] = (), upto: str | None = None, now: float | None = None
    ) -> None:
        """Mark ids seen, and everything up to `upto`, but never past `now`: an item with a
        time ahead of the clock would hide what comes later."""
        if not isinstance(ids, (list, tuple)) or len(ids) > SEEN_IDS:
            raise ChatError("bad_request", f"ids: a list of at most {SEEN_IDS} feed item ids")
        if not all(isinstance(i, str) and 0 < len(i) <= ID_MAX for i in ids):
            raise ChatError("bad_request", "ids: a list of feed item ids")
        ts = None
        if upto is not None and upto != "":
            ts = epoch(upto)
            if ts is None:
                raise ChatError("bad_request", "upto: an ISO time")
            if now is not None:
                ts = min(ts, now)

        def change(data: dict) -> dict:
            old = data.get("ids")
            old = [i for i in old if isinstance(i, str)] if isinstance(old, list) else []
            data["ids"] = list(dict.fromkeys([*old, *ids]))[-SEEN_IDS:]
            last = data.get("last_seen_ts")
            last = float(last) if isinstance(last, (int, float)) else 0.0
            data["last_seen_ts"] = max(last, ts) if ts is not None else last
            return data

        self._store().update(change)


class Feed:
    def __init__(
        self,
        *,
        sources: Callable[[], Sequence[FeedSource]],
        notices: Notices,
        ledger: Ledger,
        journal: Callable[[str, dict], None],
        clock: Any,
        accepts_notices: bool = True,
    ) -> None:
        self._accepts_notices = accepts_notices
        self._sources = sources
        self.notices = notices
        self._ledger = ledger
        self._journal = journal
        self._clock = clock
        self._running: dict[str, list[tuple[threading.Thread, float]]] = {}
        self._lock = threading.Lock()

    def _ask_all(
        self, sources: Sequence[FeedSource], since: float
    ) -> tuple[dict[str, list], list[str]]:
        """Each source in a thread of its own, all waited for at most SOURCE_TIMEOUT_S. A daemon
        thread, so that a source that hangs never keeps a command from ending; while a call is past
        its time and still runs, that source is not asked again. Two devices reading at once each
        get their own call."""
        answers: dict[str, list] = {}
        partial: list[str] = []
        started: list[tuple[str, threading.Thread]] = []

        def run(source: FeedSource) -> None:
            try:
                answers[source.id] = list(source.items(since, READ_MAX))[:READ_MAX]
            except Exception as error:  # the other sources still show
                log.info("feed source %s failed: %s", source.id, type(error).__name__)

        with self._lock:
            for source in sources:
                now = time.monotonic()
                alive = [(t, at) for t, at in self._running.get(source.id, []) if t.is_alive()]
                self._running[source.id] = alive
                if any(now - at >= SOURCE_TIMEOUT_S for _, at in alive):
                    partial.append(source.id)
                    continue
                thread = threading.Thread(target=run, args=(source,), daemon=True)
                alive.append((thread, now))
                started.append((source.id, thread))
                thread.start()
        deadline = time.monotonic() + SOURCE_TIMEOUT_S
        for ident, thread in started:
            thread.join(max(0.0, deadline - time.monotonic()))
            if thread.is_alive() or ident not in answers:
                partial.append(ident)
        return dict(answers), partial

    def _gather(self, since: float) -> tuple[list[FeedItem], list[str], list[FeedSource]]:
        sources = [s for s in self._sources() if ID_RE.fullmatch(s.id)]
        answers, partial = self._ask_all(sources, since)
        last, ids = self._ledger.read()
        found: dict[str, FeedItem] = {}
        dropped = 0
        for source in sources:
            if source.id in partial:
                continue
            for row in answers.get(source.id, []):
                item = item_from(row, source.id)
                if item is None:
                    dropped += 1
                    continue
                ts = epoch(item.ts) or 0
                if ts < since:
                    continue
                found.setdefault(item.id, replace(item, seen=item.id in ids or ts <= last))
        if dropped:
            log.info("%d feed items could not be used", dropped)
        merged = sorted(found.values(), key=lambda i: epoch(i.ts) or 0, reverse=True)
        return merged, partial, sources

    def _count(self, items: Sequence[FeedItem]) -> int:
        start = self._clock.now() - UNSEEN_WINDOW_S
        return sum(1 for i in items if not i.seen and (epoch(i.ts) or 0) >= start)

    def read(self, *, since: float, src: Sequence[str] = (), limit: int = 100) -> dict:
        start = min(since, self._clock.now() - UNSEEN_WINDOW_S)
        items, partial, sources = self._gather(start)
        shown = [i for i in items if (epoch(i.ts) or 0) >= since and (not src or i.src in src)]
        return {
            "items": [asdict(i) for i in shown[:limit]],
            "unseen": self._count(items),
            "partial": partial,
            "sources": [{"id": s.id, "label": s.label} for s in sources],
        }

    def unseen(self) -> int:
        return self._count(self._gather(self._clock.now() - UNSEEN_WINDOW_S)[0])

    def changed(self) -> int:
        """Tell the pages that the feed may have changed (a count, never a text)."""
        return self._changed()

    def _changed(self) -> int:
        count = self.unseen()
        self._journal("assistant-chat.feed", {"unseen": count})
        return count

    def mark(self, *, ids: Sequence[str] = (), upto: str | None = None) -> dict:
        self._ledger.seen(ids=ids, upto=upto, now=self._clock.now())
        return {"unseen": self._changed()}

    def notice(self, **fields: Any) -> FeedItem:
        if not self._accepts_notices:
            raise ChatError("refused", "notices are turned off in the settings of assistant-chat")
        item = self.notices.put(**fields)
        self._changed()
        return item
