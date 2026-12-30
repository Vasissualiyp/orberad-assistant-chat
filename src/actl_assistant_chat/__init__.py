"""The Assistant chat plugin of agentctl-core."""

from __future__ import annotations

from pathlib import Path
from typing import Any

__version__ = "0.1.0"

_BASE = "/api/x/assistant-chat/"


class _Contributor:
    id = "assistant-chat"
    owner = "assistant-chat"
    requires: tuple[str, ...] = ()
    optional = ("command-bridge",)

    def register(self, api: Any) -> None:
        from .feedsources import POINT, validate
        from .runtime import Runtime

        rt = Runtime(api)
        api.points.define(POINT, None, key="id", validate=validate, doc="feed sources")
        for source in rt.own_sources:
            api.points.contribute(POINT, source)
        api.services.provide("assistant-chat.conversations", rt.conversations, version="1.0")
        api.services.provide("assistant-chat.feed", rt.feed, version="1.0")
        _cli(api)
        _web(api, rt)


def _cli(api: Any) -> None:
    from agentctl_core.kernel.contrib import CliCommand

    api.points.contribute(
        "core.cli",
        CliCommand(
            name="assistant-chat",
            help="talk with your assistant and read its feed",
            target="actl_assistant_chat.cli:COMMAND",
            # conversations are the person's: agents see and send nothing
            inside_agent="refuse",
        ),
    )


def _web(api: Any, rt: Any) -> None:
    from agentctl_core.kernel.contrib import AssetBundle, Policy, RateCategory, Route, SseEvent

    from .routes import Handlers
    from .settings import contribution

    handlers = Handlers(lambda: rt.conversations, lambda: rt.feed)
    api.points.contribute("core.settings", contribution())
    api.points.contribute("core.rate_limits", RateCategory("assistant-chat-send", 12))
    api.points.contribute("core.rate_limits", RateCategory("assistant-chat-seen", 60))

    def route(method: str, path: str, handler: Any, policy: Policy) -> None:
        api.points.contribute("core.routes", Route(method, _BASE + path, handler, policy))

    owner = Policy(role="owner")
    route("GET", "status", handlers.status, owner)
    route("GET", "conversations", handlers.conversations, owner)
    route("GET", "conversations/{id}", handlers.show, owner)
    route("GET", "feed", handlers.feed, owner)
    # audit=None: core's line could hold the start of a message; the handlers write their own
    send = Policy(role="owner", human=True, rate="assistant-chat-send", max_body=131072)
    route("POST", "conversations/{id}/send", handlers.send, send)
    route("POST", "new", handlers.new, send)
    route("POST", "discuss", handlers.discuss, send)
    seen = Policy(role="owner", rate="assistant-chat-seen", own_rate=True, max_body=131072)
    route("POST", "feed/seen", handlers.seen, seen)
    api.points.contribute(
        "core.sse_events",
        SseEvent(
            name="assistant-chat.feed",
            scope="all",
            role="owner",
            project=lambda e: {"unseen": e.data.get("unseen")},
        ),
    )
    static = Path(__file__).parent / "static"
    bundle = AssetBundle(
        "assistant-chat", str(static), entries=("entry.js",), css=("assistant-chat.css", "chat.css")
    )
    api.points.contribute("core.assets", bundle)


contributor = _Contributor()
