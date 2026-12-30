"""The made-up assistant: its area over the fake program's log, and the stand-in."""

from __future__ import annotations

import json

import pytest

from orberad_assistant_chat.testing import fake_command_env, fake_conv


def test_the_reply_comes_after_a_moment(tmp_path, monkeypatch):
    monkeypatch.setenv(fake_conv.REPLY_ENV, "3600")
    ask = {"id": "r1", "params": {"text": "hello", "new": True}}
    answer = fake_conv.answer("show", {"id": "c-1"}, [ask], tmp_path)
    assert [t["role"] for t in answer["turns"]] == ["user"]
    monkeypatch.setenv(fake_conv.REPLY_ENV, "0")
    answer = fake_conv.answer("show", {"id": "c-1"}, [ask], tmp_path)
    assert [t["text"] for t in answer["turns"]] == ["hello", "echo: hello"]
    with pytest.raises(fake_conv.FakeError):
        fake_conv.answer("show", {"id": "c-2"}, [ask], tmp_path)


def test_the_area_reads_what_ask_was_told_from_the_log(tmp_path, monkeypatch):
    log = tmp_path / "log.jsonl"
    lines = [
        {"verb": "conv.list", "request": {"id": "a", "params": {}}},
        {"verb": "ask", "request": {"id": "b", "params": {"text": "one", "new": True}}},
        {"verb": "ask", "request": {"id": "c", "params": {"text": "more", "conversation": "c-1"}}},
        {"verb": "ask", "request": {"id": "d", "params": {"text": "two", "new": True}}},
    ]
    log.write_text("".join(json.dumps(line) + "\n" for line in lines))
    monkeypatch.setenv("ORBERAD_FAKE_BRIDGE_LOG", str(log))
    monkeypatch.setenv("ORBERAD_FAKE_BRIDGE_STATE", str(tmp_path))
    shown = fake_conv.handle("show", {"params": {"id": "c-1"}}, None)
    assert [t["text"] for t in shown["turns"] if t["role"] == "user"] == ["one", "more"]
    listed = fake_conv.handle("list", {"params": {}}, None)["conversations"]
    assert {"c-1", "c-2"} <= {c["id"] for c in listed}


def test_real_time_is_kept_from_the_first_call(tmp_path, monkeypatch):
    monkeypatch.setenv(fake_conv.NOW_ENV, "real")
    first = fake_conv.answer("list", {}, [], tmp_path)["conversations"]
    again = fake_conv.answer("list", {}, [], tmp_path)["conversations"]
    assert first == again and first[0]["updated"] < "2030"


def test_the_environment_for_the_fake_program(tmp_path):
    env = fake_command_env(tmp_path)
    assert env["ORBERAD_FAKE_BRIDGE_AREAS"] == "conv=orberad_assistant_chat.testing.fake_conv"


def test_calls_at_once_lose_no_time_of_each_other(tmp_path):
    """Two programs run at once: a message was first seen when the first of them saw it."""
    one, two = fake_conv.Clock(tmp_path), fake_conv.Clock(tmp_path)
    first = one.seen("hello")
    two.seen("another")
    assert set(fake_conv.Clock(tmp_path).kept["seen"]) == {"hello", "another"}
    three = fake_conv.Clock(tmp_path)
    three.kept["seen"].pop("hello")  # read before the first one wrote
    assert three.seen("hello") == first
