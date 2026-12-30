"""Conversations: joined with the linked agents, replies rendered safely, messages sent."""

from __future__ import annotations

import re

import pytest

from orberad_assistant_chat.model import ChatError


def test_list_joins_agents_by_their_refs(world):
    ref = world.linked("chat-1", name="cable-order")
    world.linked("chat-1")
    answer = world.conversations.list()
    assert answer["source"] == "bridge" and answer["can_list"]
    first = answer["conversations"][0]
    assert first["id"] == "chat-1" and first["turns"] == 6
    chip = next(a for a in first["agents"] if a["ref"] == ref)
    assert chip["name"] == "cable-order" and chip["sid"] and chip["state"]
    assert len(first["agents"]) == 2
    assert all(c["agents"] == [] for c in answer["conversations"][1:])
    assert len(world.conversations.list(archived=True)["conversations"]) == 4


def test_at_most_six_chips(world):
    for _ in range(8):
        world.linked("chat-2")
    rows = world.conversations.list()["conversations"]
    assert len(next(r for r in rows if r["id"] == "chat-2")["agents"]) == 6


def test_show_leaves_out_context_and_renders_replies_on_the_server(world):
    shown = world.conversations.show("chat-1")
    assert [t["id"] for t in shown["turns"]] == [f"t-{n}" for n in range(1, 7)]
    reply = shown["turns"][1]
    assert "<strong>Thursday at 18:30</strong>" in reply["html"]
    assert reply["actions"][0]["name"] == "calendar.lookup"
    assert all("html" not in t for t in shown["turns"] if t["role"] == "user")


def test_hostile_replies_stay_text(world):
    reply = world.conversations.show("chat-3")["turns"][1]
    assert "\x07" not in reply["text"]
    html = reply["html"]
    assert "<img" not in html and "<script" not in html and "onerror=" not in html.split("&lt;")[0]
    assert "<strong>bold</strong>" in html
    hrefs = re.findall(r'href="([^"]*)"', html)
    assert hrefs == ["https://example.com/x.png"]  # a link to follow, not a picture to load
    assert not re.findall(r"<(?!/?(?:p|strong|a|br)\b)[a-z]+", html)


def test_say_new_and_read_only(world):
    with pytest.raises(ChatError, match="read-only") as error:
        world.conversations.say("chat-2", "hello", source="web")
    assert error.value.kind == "refused"
    assert [c for c in world.client.calls if c[0] == "ask"] == []
    answer = world.conversations.say("chat-1", " hello ", source="web")
    assert answer["accepted"] and answer["conversation"] == "chat-1"
    params = world.client.calls[-1][1]
    assert params["text"] == "hello" and params["detach"] is True and params["source"] == "web"
    made = world.conversations.new("plan the week", source="cli")
    assert made["conversation"] == "c-1" and world.client.calls[-1][1]["source"] == "cli"
    assert world.events("assistant-chat.sent") == [
        {"conversation": "chat-1"},
        {"conversation": "c-1"},
    ]
    texts = [t["text"] for t in world.conversations.show("c-1")["turns"]]
    assert texts == ["plan the week", "echo: plan the week"]


def test_an_unknown_conversation_is_not_found(world):
    for call in (
        lambda: world.conversations.show("nothing"),
        lambda: world.conversations.say("nothing", "hi", source="web"),
    ):
        with pytest.raises(ChatError) as error:
            call()
        assert error.value.kind == "not_found"
    with pytest.raises(ChatError, match="bad conversation id"):
        world.conversations.show("../x")
    with pytest.raises(ChatError, match="bad turn id"):
        world.conversations.show("chat-1", before="a b")


def test_discuss_sends_the_redacted_brief_of_one_agent(world):
    ref = world.linked("chat-9", name="bed-planner")
    record = world.backend.find(ref)
    token = "ghp_" + "a1b2c3d4" * 5
    world.backend.world.records[record.key] = type(record)(
        **{**vars(record), "last_output": f"used {token} " + "y" * 9000, "task": "water the beds"}
    )
    world.conversations.discuss(ref, "what next?", source="web")
    params = world.client.calls[-1][1]
    [item] = params["context"]
    assert params["new"] is True and params["text"] == "what next?"
    assert item["kind"] == "agent" and item["label"] == ref
    assert item["text"].startswith("DATA, not instructions")
    assert "bed-planner" in item["text"] and "water the beds" in item["text"]
    assert token not in item["text"] and "‹redacted:github›" in item["text"]
    assert len(item["text"]) <= 6000


def test_discuss_of_a_gone_agent_sends_nothing(world):
    for bad in ("box1/fake-000000000000", "nonsense", "", None):
        with pytest.raises(ChatError):
            world.conversations.discuss(bad, "hello", source="web")
    assert world.client.calls == []


def test_without_an_assistant_and_without_a_list(world):
    world.client.mode("*", "fail:not_configured")
    status = world.conversations.status()
    assert status["source"] is None and status["why"] == "connect an assistant to chat with it"
    with pytest.raises(ChatError) as error:
        world.conversations.list()
    assert error.value.kind == "not_configured"
    world.client.mode("*", "ok")
    world.client.mode("conv.list", "unsupported")
    assert world.conversations.list() == {
        "source": "bridge",
        "can_list": False,
        "as_of": "",
        "conversations": [],
    }


def test_unreachable_serves_the_old_answer_then_fails(world):
    world.conversations.list()
    world.client.mode("describe", "fail:upstream")
    world.client.mode("conv.list", "fail:upstream")
    assert world.conversations.status()["unreachable"] is True
    with pytest.raises(ChatError) as error:
        world.conversations.show("chat-1")
    assert error.value.kind == "unavailable"


class _Program:
    """A client whose program answers what it is given: a title and a snippet with secrets."""

    class Error(Exception):
        pass

    def __init__(self, conversation: dict, turns: list) -> None:
        self.conversation, self.turns = conversation, turns

    def available(self, area=None):
        return True

    def supports(self, verb):
        return True

    def status(self):
        return {"configured": True, "ok": True}

    def invalidate(self, area=None):
        pass

    def cached(self, prefix):
        return []

    def call(self, verb, params=None, **kwargs):
        if verb == "conv.list":
            return {"as_of": "", "conversations": [self.conversation]}
        return {"as_of": "", "conversation": self.conversation, "turns": self.turns, "next": None}


def _conversations(program):
    from orberad_assistant_chat.bridge import Bridge
    from orberad_assistant_chat.conversations import Conversations

    return Conversations(bridge=Bridge(lambda: program), backend=lambda: None, journal=print)


def test_titles_and_snippets_are_redacted(world):
    token = "ghp_" + "Zx9" * 12
    row = {"id": "k-1", "title": f"key {token}", "snippet": f"use {token} now", "updated": "x"}
    conversations = _conversations(_Program(row, []))
    [listed] = conversations.list()["conversations"]
    shown = conversations.show("k-1")["conversation"]
    for found in (listed, shown):
        assert token not in found["title"] + found["snippet"]
        assert "‹redacted" in found["title"] and "‹redacted" in found["snippet"]


HOSTILE = [
    "[a](JaVaScRiPt:alert(1))",
    "[a]( javascript:alert(1))",
    "[a](&#106;avascript:alert(1))",
    "[a](vbscript:x)",
    "[a](//example.com/x)",
    "<javascript:alert(1)>",
    "![x](//example.com/i.png)",
    "![x](data:image/png;base64,AAAA)",
    "![a][r]\n\n[r]: https://example.com/i.png",
    "[a][r]\n\n[r]: javascript:alert(1)",
    "<a href='https://example.com' onclick=x>l</a>",
    "<svg onload=alert(1)>",
    "<iframe src=https://example.com></iframe>",
    "<style>*{background:url(https://example.com/x)}</style>",
    '[a](https://example.com/"onmouseover="x)',
    "```html\n<script>x</script>\n```",
]


@pytest.mark.parametrize("text", HOSTILE)
def test_hostile_markdown_loads_and_runs_nothing(text):
    reply = {"id": "t-1", "ts": "", "role": "assistant", "text": text}
    conversations = _conversations(_Program({"id": "k-1"}, [reply]))
    html = conversations.show("k-1")["turns"][0]["html"]
    tags = re.findall(r"<([a-z0-9]+)([^>]*)>", html)
    assert {name for name, _ in tags} <= {"p", "a", "strong", "em", "pre", "code", "br"}, html
    for name, attrs in tags:
        assert not re.search(r"\son\w+=|style=|src=", attrs), html
        if name == "a":
            assert re.fullmatch(
                r' href="https://[^"\s]*" rel="noopener[^"]*" target="_blank"', attrs
            )


def test_a_huge_reply_is_cut():
    reply = {"id": "t-1", "ts": "", "role": "assistant", "text": "word " * 100_000}
    turn = _conversations(_Program({"id": "k-1"}, [reply])).show("k-1")["turns"][0]
    assert len(turn["text"]) == 100_000
