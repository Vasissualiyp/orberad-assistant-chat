"""The service `assistant-chat.conversations`: conversations, messages and the agents linked to
them."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import asdict
from typing import Any

from agentctl_core.kernel import redact
from agentctl_core.kernel.errors import ActlError
from agentctl_core.web.render.markdown import render_markdown

from .bridge import NOT_CONFIGURED, Bridge
from .brief import context_item
from .model import TURN_RE, ChatError, ChatTurn, Conversation, conv_id, message

REFS_KEY = "assistant-chat"
CHIPS_MAX = 6
NO_AGENT = "no such agent"
READ_ONLY = "this conversation is read-only"


def _public(conversation: Conversation) -> dict:
    out = asdict(conversation)
    out["title"] = redact.text(out["title"])
    out["snippet"] = redact.text(out["snippet"])
    return out


def _turn(turn: ChatTurn) -> dict:
    out = {
        "id": turn.id,
        "ts": turn.ts,
        "role": turn.role,
        "text": turn.text,
        "actions": [asdict(a) for a in turn.actions],
    }
    if turn.role == "assistant":
        # escape-first renderer of core: the only HTML the page ever sets
        out["html"] = render_markdown(turn.text)
    return out


class Conversations:
    def __init__(
        self,
        *,
        bridge: Bridge,
        backend: Callable[[], Any],
        journal: Callable[[str, dict], None],
        follower: Any | None = None,
    ) -> None:
        self._bridge = bridge
        self._backend = backend
        self._journal = journal
        self._follower = follower  # watches a conversation until its reply is in
        self._readonly: dict[str, bool] = {}

    def status(self) -> dict:
        state = self._bridge.state()
        caps = {
            "can_list": self._bridge.can_list(),
            "can_show": self._bridge.can_show(),
            "can_ask": self._bridge.can_ask(),
        }
        if state == "unreachable":
            return {"source": "bridge", "unreachable": True, **caps}
        if state == "absent" or not any(caps.values()):
            return {"source": None, "why": NOT_CONFIGURED, **caps}
        return {"source": "bridge", **caps}

    def _agents(self) -> dict[str, list[dict]]:
        """{conversation id: chips of the main agents linked to it}."""
        backend = self._backend()
        if backend is None:
            return {}
        out: dict[str, list[dict]] = {}
        for card in backend.fleet().cards:
            conv = card.refs.get(REFS_KEY)
            if conv and card.main and len(out.setdefault(conv, [])) < CHIPS_MAX:
                out[conv].append(
                    {
                        "ref": card.ref,
                        "sid": card.sid,
                        "state": card.word,
                        "name": card.name or card.title or card.sid,
                    }
                )
        return out

    def list(self, *, archived: bool = False, limit: int = 100) -> dict:
        self._require()
        if self._bridge.state() == "ok" and not self._bridge.can_list():
            return {"source": "bridge", "can_list": False, "as_of": "", "conversations": []}
        rows, as_of, stale = self._bridge.list(archived=archived, limit=limit)
        chips = self._agents()
        self._readonly.update((row.id, row.readonly) for row in rows)
        rows = sorted(rows, key=lambda r: r.updated, reverse=True)
        out: dict[str, Any] = {
            "source": "bridge",
            "can_list": True,
            "as_of": as_of,
            "conversations": [{**_public(row), "agents": chips.get(row.id, [])} for row in rows],
        }
        if stale:
            out["stale"] = stale
        return out

    def show(
        self, conv: str, *, limit: int = 40, before: str | None = None, fresh: bool = False
    ) -> dict:
        conv = conv_id(conv)
        if before is not None and not TURN_RE.fullmatch(before):
            raise ChatError("bad_request", "bad turn id")
        self._require()
        found = self._bridge.show(conv, limit=limit, before=before, fresh=fresh)
        conversation = found["conversation"]
        self._readonly[conv] = conversation.readonly
        out = {
            **found,
            "conversation": _public(conversation),
            "turns": [_turn(t) for t in found["turns"] if t.role != "context"],
            "agents": self._agents().get(conv, []),
        }
        return out

    def _is_readonly(self, conv: str) -> bool:
        if conv not in self._readonly and self._bridge.can_show():
            self.show(conv, limit=1)
        return self._readonly.get(conv, False)

    def _require(self) -> None:
        if self._bridge.state() == "absent":
            raise ChatError("not_configured", NOT_CONFIGURED)

    def _turns_now(self, conv: str) -> int | None:
        row = next((r for r in self._bridge.cached_list() if r.id == conv), None)
        return None if row is None else row.turns

    def _sent(self, answer: dict, before: int | None) -> dict:
        conv = answer["conversation"]
        self._journal("assistant-chat.sent", {"conversation": conv})
        if self._follower is not None and conv and answer["accepted"]:
            self._follower.expect(conv, before)
        return answer

    def say(self, conv: str, text: str, *, source: str) -> dict:
        conv, text = conv_id(conv), message(text)
        self._require()
        if self._is_readonly(conv):
            raise ChatError("refused", READ_ONLY)
        before = self._turns_now(conv)
        return self._sent(self._bridge.ask(text, conversation=conv, source=source), before)

    def new(self, text: str, *, source: str, context: tuple[dict, ...] = ()) -> dict:
        text = message(text)
        self._require()
        answer = self._bridge.ask(text, new=True, source=source, context=context)
        return self._sent(answer, 0)

    def discuss(self, ref: str, text: str, *, source: str) -> dict:
        text = message(text)
        if not isinstance(ref, str) or not ref:
            raise ChatError("bad_request", "agent: a reference host/key")
        backend = self._backend()
        if backend is None:
            raise ChatError("not_found", NO_AGENT)
        try:
            view = backend.agent(ref)
        except (ActlError, KeyError, ValueError):
            raise ChatError("not_found", NO_AGENT) from None
        return self.new(text, source=source, context=(context_item(view),))
