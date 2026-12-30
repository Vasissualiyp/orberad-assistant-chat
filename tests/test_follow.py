"""The watch of a conversation after a message: until the reply is in, then the list again."""

from __future__ import annotations

import logging
import threading
from types import SimpleNamespace

import pytest
from orberad.kernel.clock import FakeClock
from orberad.kernel.store import JsonStore

from orberad_assistant_chat.follow import Follower, Wait, replied
from orberad_assistant_chat.model import ChatError, conversation_from
from orberad_assistant_chat.runtime import Runtime

MINE = "who runs the nightly checks?"


def conv(ident="chat-1", turns=6, last_role=None):
    found = {"id": ident, "turns": turns}
    return conversation_from(found | ({"last_role": last_role} if last_role else {}))


def test_the_reply_is_in_by_last_role_or_by_two_more_turns():
    wait = Wait("chat-1", before=6, until=0)
    assert not replied(None, wait)
    assert not replied(conv(turns=7, last_role="user"), wait)
    assert replied(conv(turns=8, last_role="assistant"), wait)
    # the list read before the message got there: the old reply is still the newest turn
    assert not replied(conv(turns=6, last_role="assistant"), wait)
    # the source counts turns its own way: having seen the person's turn last is enough
    assert replied(conv(turns=7, last_role="assistant"), Wait("chat-1", 6, 0, saw_user=True))
    # without last_role: two more turns than before
    assert not replied(conv(turns=7), wait)
    assert replied(conv(turns=8), wait)
    assert not replied(conv(turns=50), Wait("chat-1", before=None, until=0))


class Clock:
    def __init__(self):
        self.t = 0.0

    def __call__(self):
        return self.t


def follower(rows, *, deadline=300.0):
    clock, told = Clock(), []
    found = Follower(rows, lambda: told.append(1), deadline=deadline, now=clock)
    found._thread = threading.current_thread()  # looks are made by the test, not by a thread
    return found, clock, told


def test_waits_until_the_reply_then_reads_the_list_again_once():
    state = {"rows": [conv(turns=7, last_role="user")]}
    watch, _, told = follower(lambda: state["rows"])
    watch.expect("chat-1", 6)
    assert watch.waiting() == {"chat-1"}
    assert watch.check() is True and told == []
    state["rows"] = [conv(turns=8, last_role="assistant")]
    assert watch.check() is False and told == [1]
    assert watch.waiting() == frozenset() and watch._thread is None


def test_a_reply_that_never_comes_is_given_up_at_the_deadline():
    watch, clock, told = follower(lambda: [conv(turns=7, last_role="user")], deadline=60)
    watch.expect("chat-1", 6)
    assert watch.check() is True
    clock.t = 61
    assert watch.check() is False and told == [1], "the list is read again anyway"


def test_an_unreachable_assistant_is_looked_at_again():
    def broken():
        raise ChatError("unavailable", "no")

    watch, _, told = follower(broken)
    watch.expect("chat-1", 6)
    assert watch.check() is True and told == [] and watch.waiting() == {"chat-1"}


def test_a_second_message_meanwhile_is_waited_for_on_its_own():
    state = {"rows": [conv(turns=8, last_role="assistant")]}
    watch, _, told = follower(lambda: state["rows"])
    watch.expect("chat-1", 6)
    first = watch._waits["chat-1"]
    look = watch._look

    def look_then_send():
        rows = look()
        watch._waits["chat-1"] = Wait("chat-1", 8, 300)  # sent while the look was made
        return rows

    watch._look = look_then_send
    assert watch.check() is True, "the newer message still waits"
    assert watch._waits["chat-1"] is not first and told == [1]


def test_the_thread_looks_by_itself_and_ends():
    state = {"rows": [conv(turns=7, last_role="user")]}
    told = threading.Event()
    watch = Follower(lambda: state["rows"], told.set, steps=(0.05,))
    watch.expect("chat-1", 6)
    state["rows"] = [conv(turns=8, last_role="assistant")]
    assert told.wait(5)
    thread = watch._thread
    if thread is not None:
        thread.join(5)
    assert watch._thread is None and watch.waiting() == frozenset()


class NoLastRole:
    """A bridge client whose program does not say who wrote the last turn."""

    def __init__(self, client):
        self._client = client
        self.while_listing = lambda: None

    def __getattr__(self, name):
        return getattr(self._client, name)

    def call(self, verb, params=None, **kwargs):
        if verb != "conv.list":
            return self._client.call(verb, params, **kwargs)
        if kwargs.get("ttl"):
            self.while_listing()
        answer = self._client.call(verb, params, **kwargs)
        for row in answer["conversations"]:
            row.pop("last_role", None)
        return answer


class Api:
    """What the plugin's runtime takes from core."""

    def __init__(self, root):
        self.root, self.events, self.clock = root, [], FakeClock(start=1_906_545_600.0)
        self.settings, self.log = {}, logging.getLogger("test")

    def store(self, name):
        return JsonStore(self.root / f"{name}.json")

    def journal(self):
        return self

    def append(self, event):
        self.events.append(event.name)

    def on_ready(self, ready):
        self.ready = ready


@pytest.fixture
def sent(tmp_path, standin, monkeypatch):
    """A message whose reply is in, and a list the page read between the two."""
    monkeypatch.setenv("ORBERAD_ASSISTANT_CHAT_FAKE_REPLY_S", "3600")
    client, api = NoLastRole(standin), Api(tmp_path)
    runtime = Runtime(api)
    services = {"command-bridge.client": client}
    api.ready(
        SimpleNamespace(
            services=SimpleNamespace(get=lambda name, _: services.get(name)),
            points=SimpleNamespace(items=lambda _: runtime.own_sources),
        )
    )
    runtime.follower._thread = threading.current_thread()  # looks are made by the test
    runtime.conversations.list()
    runtime.conversations.say("chat-1", MINE, source="web")
    runtime.conversations.list()
    monkeypatch.setenv("ORBERAD_ASSISTANT_CHAT_FAKE_REPLY_S", "0")
    return SimpleNamespace(runtime=runtime, client=client, api=api, standin=standin)


def news(sent):
    return [i["text"] for i in sent.runtime.feed.read(since=0)["items"]]


def test_the_persons_words_are_no_news_while_the_list_is_read_again(sent):
    seen = []
    sent.client.while_listing = lambda: seen.append(news(sent))
    assert sent.runtime.follower.check() is False
    assert len(seen) == 1 and MINE not in seen[0]
    assert f"echo: {MINE}" in news(sent)


def test_a_list_that_cannot_be_read_again_is_tried_at_the_next_look(sent):
    def broken():
        raise sent.standin.Error("unavailable", "no")

    sent.client.while_listing = broken
    assert sent.runtime.follower.check() is True
    assert MINE not in news(sent) and "assistant-chat.feed" not in sent.api.events
    sent.client.while_listing = lambda: None
    assert sent.runtime.follower.check() is False
    assert f"echo: {MINE}" in news(sent) and "assistant-chat.feed" in sent.api.events


def test_a_list_never_read_again_is_given_up_at_the_deadline():
    def broken():
        raise ChatError("unavailable", "no")

    watch, clock, told = follower(lambda: [conv(turns=8, last_role="assistant")], deadline=60)
    watch._reread = broken
    watch.expect("chat-1", 6)
    assert watch.check() is True and watch.waiting() == {"chat-1"}
    clock.t = 61
    assert watch.check() is False and told == [] and watch.waiting() == frozenset()
