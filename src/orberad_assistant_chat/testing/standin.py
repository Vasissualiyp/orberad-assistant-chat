"""An in-process stand-in for the service `command-bridge.client` 1.0 with `ask` and the area
`conv`.

For tests and screenshots without the bridge plugin. ORBERAD_CONTRIB entry:
`orberad_assistant_chat.testing.standin:STANDIN`. In its state directory it writes `calls.jsonl` and
`asks.jsonl` and reads `modes.json` ({verb or "*": "ok" | "fail:<kind>" | "slow:<seconds>" |
"unsupported"}; the verb "describe" decides whether the program can be reached)."""

from __future__ import annotations

import json
import os
import tempfile
import time
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from . import fake_conv

STATE_ENV = "ORBERAD_ASSISTANT_CHAT_STANDIN_STATE"
VERBS = {"conv.list": {"ttl": 30}, "conv.show": {"ttl": 10}, "ask": {"stream": True}}
_NO_STALE = ("forbidden", "not_found", "usage", "unsupported")


class Error(Exception):
    """The shape of the bridge's client error."""

    def __init__(self, kind: str, message: str = "", *, stale: dict | None = None) -> None:
        super().__init__(message)
        self.kind, self.message, self.stale = kind, message, stale


class StandinClient:
    Error = Error

    def __init__(self, state_dir: Path | str | None = None) -> None:
        self._state = Path(state_dir) if state_dir else None
        self._modes: dict[str, str] = {}
        self._cache: dict[str, tuple[float, float, dict]] = {}  # key -> (at, ttl, answer)
        self.calls: list[tuple[str, dict, dict]] = []  # (verb, params, keyword arguments)

    @property
    def state_dir(self) -> Path:
        if self._state is None:
            self._state = Path(os.environ.get(STATE_ENV) or tempfile.mkdtemp())
        self._state.mkdir(parents=True, exist_ok=True)
        return self._state

    def mode(self, verb: str, mode: str) -> None:
        self._modes[verb] = mode

    def _mode(self, verb: str) -> str:
        try:
            found = json.loads((self.state_dir / "modes.json").read_text("utf-8"))
        except (OSError, ValueError):
            found = {}
        modes = {**self._modes, **found}
        return modes.get(verb, modes.get("*", "ok"))

    def _write(self, name: str, row: dict) -> None:
        with open(self.state_dir / name, "a", encoding="utf-8") as handle:
            handle.write(json.dumps(row) + "\n")

    def asks(self) -> list[dict]:
        try:
            text = (self.state_dir / "asks.jsonl").read_text("utf-8")
        except OSError:
            return []
        # a line still being written by another thread has no newline yet
        return [json.loads(line) for line in text.split("\n")[:-1]]

    def _run(self, verb: str, params: dict) -> dict:
        if verb not in self.describe()["verbs"]:
            raise Error("unsupported", "not offered")
        kind, _, arg = self._mode(verb).partition(":")
        if kind == "fail":
            raise Error(arg, f"stand-in failure: {arg}")
        if kind == "slow":
            time.sleep(float(arg))
        if verb == "ask":
            self._write("asks.jsonl", {"id": os.urandom(8).hex(), "params": params})
            asks = self.asks()
            made = sum(
                1 for a in asks if a["params"].get("new") or not a["params"].get("conversation")
            )
            cid = None if params.get("new") else params.get("conversation")
            # the id fake_conv gives this message's turn
            turn = f"a-{len(asks) - 1}"
            return {"ok": True, "accepted": True, "conversation": cid or f"c-{made}", "turn": turn}
        try:
            return fake_conv.answer(verb.partition(".")[2], params, self.asks(), self.state_dir)
        except fake_conv.FakeError as error:
            raise Error(error.kind, str(error)) from None

    def call(self, verb: str, params: dict | None = None, **kwargs: Any) -> dict:
        params = params or {}
        self.calls.append((verb, params, kwargs))
        self._write("calls.jsonl", {"verb": verb, "params": params})
        key = f"{verb} {json.dumps(params, sort_keys=True, separators=(',', ':'))}"
        ttl = kwargs.get("ttl")
        try:
            answer = self._run(verb, params)
        except Error as error:
            if not ttl or key not in self._cache or error.kind in _NO_STALE:
                raise
            at, _, old = self._cache[key]
            since = datetime.fromtimestamp(at, UTC).isoformat(timespec="seconds")
            return {**old, "stale": {"since": since, "error": error.kind}}
        if ttl:
            self._cache[key] = (time.time(), ttl, answer)
        return answer

    def cached(self, prefix: str) -> list[tuple[str, dict]]:
        found = sorted(self._cache.items(), key=lambda item: item[1][0], reverse=True)
        return [(key, answer) for key, (_, _, answer) in found if key.startswith(prefix)]

    def invalidate(self, area: str | None = None) -> None:
        for key in list(self._cache):
            if area is None or key.startswith(f"{area}."):
                del self._cache[key]

    def describe(self, *, refresh: bool = False) -> dict:
        kind, _, arg = self._mode("describe").partition(":")
        if kind == "fail":
            raise Error("unavailable", f"stand-in failure: {arg}")
        verbs = {v: e for v, e in VERBS.items() if self._mode(v) != "unsupported"}
        areas = {"conv": "1.0"} if any(v.startswith("conv.") for v in verbs) else {}
        return {"ok": True, "contract": "1.0", "verbs": verbs, "areas": areas}

    def available(self, area: str | None = None) -> bool:
        if self._mode("*") == "fail:not_configured":
            return False
        try:
            areas = self.describe()["areas"]
        except Error:
            return False
        return area is None or area in areas

    def supports(self, verb: str) -> bool:
        return self.available() and verb in self.describe()["verbs"]

    def status(self) -> dict:
        configured = self._mode("*") != "fail:not_configured"
        return {"configured": configured, "ok": self.available(), "areas": {}, "error": ""}


class StandinBridge:
    """Contributor that provides the stand-in as `command-bridge.client`."""

    id = "command-bridge-standin"
    owner = "command-bridge"
    requires: tuple[str, ...] = ()
    optional: tuple[str, ...] = ()

    def register(self, api: Any) -> None:
        api.services.provide("command-bridge.client", StandinClient(), version="1.0")


STANDIN = StandinBridge()
