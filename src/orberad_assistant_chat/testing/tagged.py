"""For browser tests and screenshots on the fixture server only: two made-up agents linked to the
first conversation. ORBERAD_CONTRIB entry: `orberad_assistant_chat.testing.tagged:TAGGED`."""

from __future__ import annotations

from typing import Any

from orberad.model.types import Actor, StartSpec

AGENTS = ("build-docs", "nightly-tests")


class TaggedAgents:
    id = "assistant-chat-tagged-agents"
    owner = "assistant-chat-tagged-agents"
    requires: tuple[str, ...] = ()
    optional: tuple[str, ...] = ()

    def register(self, api: Any) -> None:
        api.on_ready(self._start)

    def _start(self, booted: Any) -> None:
        backend = booted.services.require("core.backend")
        if not hasattr(backend, "step"):  # the fixture backend only: it starts no process
            return
        for name in AGENTS:
            spec = StartSpec(
                kind="fake",
                cwd="/home/alice/src/demo-project",
                actor=Actor("cli", human=True),
                name=name,
                refs={"assistant-chat": "chat-1"},
            )
            backend.start(spec)


TAGGED = TaggedAgents()
