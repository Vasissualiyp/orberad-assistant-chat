"""Text from outside is cleaned and capped; rows that cannot be used are dropped."""

from __future__ import annotations

import pytest

from orberad_assistant_chat import model
from orberad_assistant_chat.model import ChatError


def test_control_characters_go_and_newlines_stay():
    assert model.plain("a\x07b\x1b[31mc\r\nd\te\u202ef", 100) == "ab[31mc\nd\tef"
    assert model.plain(None, 10) == "" and model.plain("abcdef", 3) == "abc"
    assert model.plain("x\ud800y", 10) == "xy"


def test_message_is_stripped_and_limited():
    assert model.message("  hi\r\nthere \x07 ") == "hi\nthere"
    for bad in ("", " \n ", "\x07", None, 5):
        with pytest.raises(ChatError, match="nothing to send"):
            model.message(bad)
    with pytest.raises(ChatError, match="limited to 20000"):
        model.message("x" * 20_001)
    assert len(model.message("x" * 20_000)) == 20_000


@pytest.mark.parametrize("bad", ["", "a b", "../x", "..", ".", "a" * 65, "a/b", None, 7])
def test_conversation_ids(bad):
    with pytest.raises(ChatError, match="bad conversation id"):
        model.conv_id(bad)


def test_times():
    assert model.parse_time("2h", now=10_000) == 10_000 - 7200
    assert model.parse_time("90s", now=100) == 10
    assert model.parse_time("") is None
    assert model.parse_time("2030-01-01T00:00:00Z") == model.epoch("2030-01-01T00:00:00+00:00")
    with pytest.raises(ChatError, match="since"):
        model.parse_time("yesterday-ish")


def test_tolerant_conversations_and_turns():
    assert model.conversation_from({"title": "no id"}) is None
    assert model.conversation_from({"id": "../x"}) is None
    found = model.conversation_from(
        {"id": "a", "title": "two\nlines", "turns": -1, "readonly": "yes", "x": 1}
    )
    assert found.title == "two lines" and found.turns == 0 and found.readonly is False
    turn = model.turn_from(
        {
            "id": "t",
            "role": "system",
            "text": "a\x00b",
            "actions": [{"name": "do", "status": "weird", "ms": "1"}, {"status": "ok"}, 3],
        }
    )
    assert turn.role == "assistant" and turn.text == "ab"
    assert turn.actions == (model.Action("do", "ok", None, ""),)
    assert model.turn_from({"text": "no id"}) is None


def test_feed_items_are_checked_and_capped():
    row = {"id": "x:1", "ts": "2030-01-01T00:00:00Z", "title": " A\nB " + "c" * 200}
    item = model.item_from(row, "x")
    assert item.src == "x" and item.title.startswith("A B") and len(item.title) == 120
    assert item.tone == "info" and item.ref is None and item.route is None
    good = model.item_from({**row, "tone": "error", "ref": "box1/k", "route": "x/a/C-1"}, "x")
    assert (good.tone, good.ref, good.route) == ("error", "box1/k", "x/a/C-1")
    for route in ("/x/y", "x/../y", "javascript:alert(1)//x y", "https://example.com/?a"):
        assert model.item_from({**row, "route": route}, "x").route is None, route
    for bad in ({**row, "id": ""}, {**row, "ts": "soon"}, {**row, "title": " "}, "row", None):
        assert model.item_from(bad, "x") is None
