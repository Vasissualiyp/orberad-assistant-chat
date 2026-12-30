"""The routes. All need an owner device: conversations and the feed are personal."""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from agentctl_core.web.http import HttpError

from .conversations import Conversations
from .feed import READ_MAX, Feed
from .model import ChatError, parse_time

STATUS = {
    "bad_request": 400,
    "not_found": 404,
    "not_configured": 409,
    "unavailable": 503,
    "unsupported": 409,
    "refused": 409,
}
SOURCE = "web"


def http(error: ChatError) -> HttpError:
    return HttpError(STATUS[error.kind], error.kind, error.message)


def _read(call: Callable[[], Any]) -> Any:
    try:
        return call()
    except ChatError as error:
        if error.kind == "not_configured":
            return {"source": None, "why": error.message}
        raise http(error) from None


def _number(req: Any, name: str, default: int, top: int) -> int:
    found = req.arg(name) or str(default)
    if not (found.isascii() and found.isdigit() and len(found) <= 4 and 1 <= int(found) <= top):
        raise HttpError(400, "bad_request", f"{name}: a number from 1 to {top}")
    return int(found)


def _body(req: Any) -> dict:
    return req.json if isinstance(req.json, dict) else {}


class Handlers:
    def __init__(self, conversations: Callable[[], Conversations], feed: Callable[[], Feed]):
        self._conv, self._feed = conversations, feed

    def status(self, req: Any) -> Any:
        return _read(lambda: self._conv().status())

    def conversations(self, req: Any) -> Any:
        archived = req.arg("archived") == "1"
        limit = _number(req, "limit", 100, 200)
        return _read(lambda: self._conv().list(archived=archived, limit=limit))

    def show(self, req: Any) -> Any:
        limit = _number(req, "limit", 40, 200)
        before, fresh = req.arg("before") or None, req.arg("fresh") == "1"
        return _read(
            lambda: self._conv().show(req.params["id"], limit=limit, before=before, fresh=fresh)
        )

    def _write(self, req: Any, target: str, chars: int, context: int, call: Callable) -> Any:
        """Run a write and keep a line of it: how much was sent where, never what."""
        result, code = "ok", None
        try:
            answer = call()
            target = answer.get("conversation") or target
            return answer
        except ChatError as error:
            result, code = "error", error.kind
            raise http(error) from None
        finally:
            req.app.audit.write(
                "assistant-chat.send",
                result=result,
                code=code,
                actor=req.actor,
                target=target,
                args={"chars": chars, "context": context},
            )

    def send(self, req: Any) -> Any:
        text = _body(req).get("text")
        conv = req.params["id"]
        chars = len(text) if isinstance(text, str) else 0
        return self._write(req, conv, chars, 0, lambda: self._conv().say(conv, text, source=SOURCE))

    def new(self, req: Any) -> Any:
        text = _body(req).get("text")
        chars = len(text) if isinstance(text, str) else 0
        return self._write(req, "new", chars, 0, lambda: self._conv().new(text, source=SOURCE))

    def discuss(self, req: Any) -> Any:
        body = _body(req)
        text, ref = body.get("text"), body.get("agent")
        chars = len(text) if isinstance(text, str) else 0
        return self._write(
            req, "new", chars, 1, lambda: self._conv().discuss(ref, text, source=SOURCE)
        )

    def feed(self, req: Any) -> Any:
        limit = _number(req, "limit", 100, READ_MAX)
        src = tuple(s for s in (req.arg("src") or "").split(",") if s)[:20]
        try:
            since = parse_time(req.arg("since") or "1d")
            return self._feed().read(since=since or 0, src=src, limit=limit)
        except ChatError as error:
            raise http(error) from None

    def seen(self, req: Any) -> Any:
        body = _body(req)
        upto = body.get("upto")
        if upto is not None and not isinstance(upto, str):
            raise HttpError(400, "bad_request", "upto: an ISO time")
        try:
            return self._feed().mark(ids=body.get("ids", []), upto=upto)
        except ChatError as error:
            raise http(error) from None
