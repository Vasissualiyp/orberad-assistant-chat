"""The parts of the plugin, wired to what core offers. Building it writes and runs nothing."""

from __future__ import annotations

from typing import Any

from agentctl_core.kernel.types import Event

from .bridge import Bridge
from .conversations import Conversations
from .feed import Feed, Ledger, Notices
from .feedsources import POINT, NoticesSource, RepliesSource
from .follow import Follower
from .settings import values


class Runtime:
    def __init__(self, api: Any) -> None:
        self._api = api
        self.booted: Any | None = None
        # read once: a changed setting counts from the next start
        self.settings = values(api.settings)
        self.bridge = Bridge(lambda: self.service("command-bridge.client"))
        self.follower = Follower(self.bridge.look, self._replied, reread=self.bridge.refresh)
        self.conversations = Conversations(
            bridge=self.bridge,
            backend=lambda: self.service("core.backend"),
            journal=self.journal,
            follower=self.follower,
        )
        self.notices = Notices(lambda: api.store("notices"), api.clock)
        self.feed = Feed(
            sources=self._sources,
            notices=self.notices,
            ledger=Ledger(lambda: api.store("seen")),
            journal=self.journal,
            clock=api.clock,
            accepts_notices=self.settings["notices"],
        )
        self.own_sources = (
            NoticesSource(self.notices, lambda: self.settings["notices"]),
            RepliesSource(
                self.bridge, lambda: self.settings["replies_in_feed"], self.follower.waiting
            ),
        )
        api.on_ready(self._ready)

    def _replied(self) -> None:
        """A reply is in and the kept list is read again: the pages are told."""
        self.feed.changed()

    def _ready(self, booted: Any) -> None:
        self.booted = booted

    def _sources(self) -> tuple:
        return () if self.booted is None else self.booted.points.items(POINT)

    def service(self, name: str) -> Any | None:
        return None if self.booted is None else self.booted.services.get(name, ">=1,<2")

    def journal(self, name: str, data: dict) -> None:
        """An event of the plugin: a conversation id or a count, never a text."""
        event = Event(name=name, scope=None, origin="plugin:assistant-chat", data=data)
        try:
            self._api.journal().append(event)
        except (OSError, ValueError) as error:
            # The change itself is done; losing the live update is not a failure of it.
            self._api.log.warning("could not record %s: %s", name, type(error).__name__)
