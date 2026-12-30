"""The only module that knows the command bridge: the verb `ask` and this plugin's area `conv`."""

from __future__ import annotations

from collections.abc import Callable, Mapping, Sequence
from typing import Any

from agentctl_core.kernel import redact

from .model import ChatError, ChatTurn, Conversation, conversation_from, one_line, turn_from

TTL_LIST = 30
LIST_LIMIT = 100  # the list the page and the command line ask for, kept by the bridge
TTL_SHOW = 10
ASK_TIMEOUT = 60  # `ask` is detached: it only has to be accepted
CONTEXT = "assistant-chat"  # names the caller in the bridge's audit line

NOT_CONFIGURED = "connect an assistant to chat with it"
NOT_OFFERED = "your assistant does not offer this"
UNREACHABLE = "your assistant cannot be reached right now"
NOT_FOUND = "no such conversation"


def map_error(exc: Exception) -> ChatError:
    kind = getattr(exc, "kind", None)
    if kind == "not_found":
        return ChatError("not_found", NOT_FOUND)
    if kind == "not_configured":
        return ChatError("not_configured", NOT_CONFIGURED)
    if kind == "unsupported":
        return ChatError("unsupported", NOT_OFFERED)
    if kind in ("forbidden", "usage"):
        said = redact.text(one_line(getattr(exc, "message", ""), 300))
        fallback = "your assistant refused this"
        return ChatError("refused" if kind == "forbidden" else "bad_request", said or fallback)
    return ChatError("unavailable", UNREACHABLE)


def _stale(envelope: Mapping[str, Any]) -> dict[str, str] | None:
    stale = envelope.get("stale")
    if not isinstance(stale, Mapping):
        return None
    return {key: one_line(stale.get(key), 40) for key in ("since", "error")}


def _rows(found: Any, make: Callable[[Any], Any]) -> list:
    rows = found if isinstance(found, list) else []
    return [item for row in rows if (item := make(row)) is not None]


def _text_or_none(value: Any) -> str | None:
    return one_line(value, 80) or None


class Bridge:
    def __init__(self, client_getter: Callable[[], Any]) -> None:
        self._getter = client_getter
        self._last: list[Conversation] = []  # the list as it was last answered

    def state(self) -> str:
        """ "ok", "absent" (no assistant is connected) or "unreachable"."""
        client = self._getter()
        if client is None:
            return "absent"
        if client.available():
            return "ok"
        status = client.status()
        return "unreachable" if status.get("configured") and not status.get("ok") else "absent"

    def _supports(self, verb: str) -> bool:
        client = self._getter()
        return client is not None and bool(client.supports(verb))

    def can_list(self) -> bool:
        return self._supports("conv.list")

    def can_show(self) -> bool:
        return self._supports("conv.show")

    def can_ask(self) -> bool:
        return self._supports("ask")

    def _call(self, verb: str, params: dict, **kwargs: Any) -> Mapping[str, Any]:
        client = self._getter()
        if client is None:
            raise ChatError("not_configured", NOT_CONFIGURED)
        try:
            answer = client.call(verb, params, context_source=CONTEXT, **kwargs)
        except client.Error as error:
            raise map_error(error) from None
        if not isinstance(answer, Mapping):
            raise ChatError("unavailable", UNREACHABLE)
        return answer

    def list(self, *, archived: bool, limit: int) -> tuple[list[Conversation], str, dict | None]:
        # never a shorter list: the feed reads the newest one the bridge keeps, whoever asked for it
        params = {"archived": archived, "limit": max(limit, LIST_LIMIT)}
        answer = self._call("conv.list", params, ttl=TTL_LIST)
        rows = _rows(answer.get("conversations"), conversation_from)
        self._last = rows
        return rows[:limit], one_line(answer.get("as_of"), 40), _stale(answer)

    def look(self) -> list[Conversation]:
        """The list as it is now, not from the cache and not kept."""
        answer = self._call("conv.list", {"archived": False, "limit": LIST_LIMIT}, ttl=0)
        return _rows(answer.get("conversations"), conversation_from)

    def refresh(self) -> None:
        """Read the list again, so that what the bridge keeps (for the page, the command line
        and the feed) is the list as it is now."""
        client = self._getter()
        if client is not None:
            client.invalidate("conv")
        self.list(archived=False, limit=LIST_LIMIT)

    def cached_list(self) -> list[Conversation]:
        """The newest list the bridge still holds, without starting the program. Sending a message
        empties the bridge's cache; the replies must not leave the feed until the next list, so the
        last answer is kept here too."""
        client = self._getter()
        if client is None:
            return []
        for _key, answer in client.cached("conv.list "):
            return _rows(answer.get("conversations"), conversation_from)
        return list(self._last)

    def show(self, conv: str, *, limit: int, before: str | None, fresh: bool) -> dict:
        params: dict[str, Any] = {"id": conv, "limit": limit}
        if before:
            params["before"] = before
        answer = self._call("conv.show", params, ttl=0 if fresh else TTL_SHOW)
        conversation = conversation_from(answer.get("conversation"))
        if conversation is None or conversation.id != conv:
            raise ChatError("unavailable", UNREACHABLE)
        turns: list[ChatTurn] = _rows(answer.get("turns"), turn_from)
        out: dict[str, Any] = {
            "conversation": conversation,
            "turns": turns[-limit:],
            "next": _text_or_none(answer.get("next")),
            "as_of": one_line(answer.get("as_of"), 40),
        }
        if stale := _stale(answer):
            out["stale"] = stale
        return out

    def ask(
        self,
        text: str,
        *,
        source: str,
        conversation: str | None = None,
        new: bool = False,
        context: Sequence[dict] = (),
    ) -> dict:
        params: dict[str, Any] = {
            "text": text,
            "new": new,
            "context": list(context),
            "detach": True,
            "source": source,
        }
        if conversation:
            params["conversation"] = conversation
        client = self._getter()
        try:
            answer = self._call("ask", params, timeout=ASK_TIMEOUT)
        finally:
            # also after a failure: the message may have arrived
            if client is not None:
                client.invalidate("conv")
        found = answer.get("conversation")
        ok = isinstance(found, str) and conversation_from({"id": found}) is not None
        return {
            "accepted": answer.get("accepted", True) is not False,
            "conversation": found if ok else conversation,
            "turn": _text_or_none(answer.get("turn")),
        }
