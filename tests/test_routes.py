"""The routes: owner devices only, a person for every message, no text in the logs."""

from __future__ import annotations

import json

import pytest

from web_server import BASE, Api

SECRET_TEXT = "zebra-word about the server room"


@pytest.fixture
def api():
    found = Api()
    try:
        yield found
    finally:
        found.stop()


READS = ("status", "conversations", "conversations/chat-1", "feed")
WRITES = (
    ("conversations/chat-1/send", {"text": "a", "via": "click"}),
    ("new", {"text": "a", "via": "click"}),
    ("discuss", {"agent": "box1/x", "text": "a", "via": "click"}),
    ("feed/seen", {"ids": []}),
)


def test_a_viewer_gets_nothing(api):
    viewer = api.server.session(role="viewer")
    for path in READS:
        assert viewer.get(BASE + path).status == 403, path
    for path, body in WRITES:
        assert viewer.post(BASE + path, body).status == 403, path
    assert api.client.calls == []


def test_reads(api):
    assert api.get("status")["can_ask"] is True
    assert len(api.get("conversations")["conversations"]) == 3
    assert len(api.get("conversations?archived=1&limit=200")["conversations"]) == 4
    shown = api.get("conversations/chat-1?limit=2")
    assert len(shown["turns"]) == 2 and shown["next"] == "t-5" and shown["agents"] == []
    assert api.get("conversations/chat-1?before=t-5&fresh=1")["turns"][-1]["id"] == "t-4"
    assert api.get("conversations/nothing", 404)["code"] == "not_found"
    for bad in ("conversations?limit=0", "conversations?limit=201", "conversations/chat-1?limit=x"):
        api.get(bad, 400)
    api.get("conversations/a%20b", 400)
    feed = api.get("feed?since=1w&src=assistant,notices")
    assert feed["unseen"] >= 1 and feed["partial"] == []
    api.get("feed?since=later", 400)
    api.get("feed?limit=501", 400)


def test_sending_needs_a_person_and_says_how(api):
    reply = api.owner.post(BASE + "conversations/chat-1/send", {"text": "hi"})
    assert reply.status == 403 and reply.json()["code"] == "human_only"
    sent = api.post("conversations/chat-1/send", {"text": "hi", "via": "key"})
    assert sent["conversation"] == "chat-1" and api.client.calls[-1][1]["source"] == "web"
    assert api.post("new", {"text": "hello", "via": "click"})["conversation"] == "c-1"
    ref = api.backend.fleet().cards[0].ref
    api.post("discuss", {"agent": ref, "text": "why?", "via": "click"})
    assert api.client.calls[-1][1]["context"][0]["label"] == ref
    api.post("discuss", {"agent": "box1/none", "text": "why?", "via": "click"}, 404)
    api.post("conversations/chat-2/send", {"text": "hi", "via": "click"}, 409)
    api.post("new", {"text": "  ", "via": "click"}, 400)
    api.post("new", {"text": "x" * 20_001, "via": "click"}, 400)


def test_twelve_messages_a_minute(api):
    for _ in range(12):
        api.post("new", {"text": "hi", "via": "click"})
    reply = api.owner.post(BASE + "new", {"text": "hi", "via": "click"})
    assert reply.status == 429


def test_logs_keep_lengths_and_never_texts(api):
    api.post("new", {"text": SECRET_TEXT, "via": "click"})
    api.post("conversations/chat-1/send", {"text": SECRET_TEXT, "via": "click"})
    api.post("conversations/chat-2/send", {"text": SECRET_TEXT, "via": "click"}, 409)
    api.post("feed/seen", {"upto": "2030-06-02T00:00:00Z"})
    sends = [line for line in api.lines("audit") if line["action"] == "assistant-chat.send"]
    assert [(line["target"], line["result"]) for line in sends] == [
        ("c-1", "ok"),
        ("chat-1", "ok"),
        ("chat-2", "error"),
    ]
    assert sends[0]["args"] == {"chars": len(SECRET_TEXT), "context": 0}
    written = json.dumps(api.lines("audit") + api.lines("journal"))
    assert "zebra-word" not in written and "release" not in written.lower()
    assert "assistant-chat.sent" in written and "assistant-chat.feed" in written


def test_marking_seen(api):
    api.get("conversations")
    before = api.get("feed")
    assert before["unseen"] == 2  # the conversation ending with your own words is no news
    first = before["items"][0]["id"]
    assert api.post("feed/seen", {"ids": [first]}) == {"unseen": 1}
    api.post("feed/seen", {"ids": "x"}, 400)
    api.post("feed/seen", {"upto": 5}, 400)


def test_without_an_assistant_the_feed_still_loads(api):
    api.client.mode("*", "fail:not_configured")
    quiet = {"source": None, "why": "connect an assistant to chat with it"}
    assert api.get("conversations") == quiet
    assert api.get("conversations/chat-1") == quiet
    assert api.get("feed")["partial"] == []
    api.post("new", {"text": "hi", "via": "click"}, 409)


def test_unreachable(api):
    api.client.mode("conv.list", "fail:unavailable")
    reply = api.get("conversations", 503)
    assert reply["error"] == "your assistant cannot be reached right now"
