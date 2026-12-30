"""What "Discuss" sends along is small, redacted and marked as data."""

from __future__ import annotations

from types import SimpleNamespace

from orberad_assistant_chat.brief import CONTEXT_MAX, context_item


def view(**record):
    card = SimpleNamespace(
        ref="box1/fake-1",
        sid="abc12",
        name=None,
        title="",
        kind="fake",
        host="box1",
        place="demo-project",
        word="idle",
        attention="",
    )
    return SimpleNamespace(card=card, record=record, brief=None)


def test_empty_fields_are_left_out():
    text = context_item(view())["text"]
    assert text.splitlines()[1] == "agent abc12 (fake on box1, demo-project), state idle"
    assert len(text.splitlines()) == 2


def test_a_secret_across_the_cut_does_not_leak():
    token = "sk-ant-api03-" + "Z" * 40
    item = context_item(view(last_output="w " * 390 + token, summary="x" * 9000))
    assert "sk-ant" not in item["text"] and len(item["text"]) <= CONTEXT_MAX
