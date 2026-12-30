"""After a message is sent, its conversation is watched until the reply is in. Then the list the
bridge keeps is read again and the pages are told. A list read between the person's turn and the
reply is therefore never kept, and the conversation gives no feed item while it waits for its
reply.

One thread at most. The first message starts it, and it ends when nothing is left to wait for."""

from __future__ import annotations

import logging
import threading
import time
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from typing import Any

from .model import ChatError, Conversation

log = logging.getLogger("orberad.assistant-chat")

STEPS = (1.0, 1.0, 2.0, 2.0, 3.0, 3.0, 5.0, 5.0, 10.0)  # seconds between looks
DEADLINE_S = 300.0  # a reply that takes longer is noticed at the next list


@dataclass
class Wait:
    conv: str
    before: int | None  # turns before the message, when known
    until: float
    saw_user: bool = field(default=False)  # a look found the person's turn last


def replied(row: Conversation | None, wait: Wait) -> bool:
    """Is the reply to the message in? `last_role` says so when the source gives it; without it,
    two more turns than before (the message and its reply) do."""
    if row is None:
        return False
    grown = wait.before is not None and row.turns >= wait.before + 2
    if row.last_role:
        return row.last_role == "assistant" and (wait.saw_user or grown)
    return grown


class Follower:
    def __init__(
        self,
        look: Callable[[], Sequence[Conversation]],
        on_reply: Callable[[], Any],
        *,
        reread: Callable[[], Any] = lambda: None,
        steps: Sequence[float] = STEPS,
        deadline: float = DEADLINE_S,
        now: Callable[[], float] = time.monotonic,
    ) -> None:
        self._look, self._on_reply, self._reread = look, on_reply, reread
        self._steps, self._deadline, self._now = tuple(steps), deadline, now
        self._lock = threading.Lock()
        self._wake = threading.Event()
        self._waits: dict[str, Wait] = {}
        self._thread: threading.Thread | None = None

    def waiting(self) -> frozenset[str]:
        """The conversations whose reply has not come yet."""
        with self._lock:
            return frozenset(self._waits)

    def expect(self, conv: str, before: int | None) -> None:
        with self._lock:
            self._waits[conv] = Wait(conv, before, self._now() + self._deadline)
            self._wake.set()
            if self._thread is None:
                self._thread = threading.Thread(
                    target=self._run, name="assistant-chat-follow", daemon=True
                )
                self._thread.start()

    def _run(self) -> None:
        step = 0
        while True:
            if self._wake.wait(self._steps[min(step, len(self._steps) - 1)]):
                self._wake.clear()  # a new message: look soon again
                step = 0
                continue
            step += 1
            if not self.check():
                return

    def check(self) -> bool:
        """One look. False, with the thread let go, when nothing is left to wait for."""
        with self._lock:
            waits = list(self._waits.values())
        try:
            rows: dict[str, Conversation] | None = {row.id: row for row in self._look()}
        except ChatError as error:
            log.info("could not look for a reply: %s", error.kind)
            rows = None
        now = self._now()
        done = []
        for wait in waits:
            row = rows.get(wait.conv) if rows is not None else None
            if row is not None and row.last_role == "user":
                wait.saw_user = True
            if (rows is not None and replied(row, wait)) or now >= wait.until:
                done.append(wait)
        fresh = False
        if done:
            # still waited for meanwhile: until the list is read again, the kept one may end with
            # the person's own turn, which is no news
            try:
                self._reread()
                fresh = True
            except ChatError as error:
                log.info("could not read the list again: %s", error.kind)
                done = [wait for wait in done if now >= wait.until]  # the others: next look
        with self._lock:
            for wait in done:
                if self._waits.get(wait.conv) is wait:  # not a newer message meanwhile
                    del self._waits[wait.conv]
        if fresh:
            self._on_reply()
        with self._lock:
            if self._waits:
                return True
            self._thread = None
            return False
