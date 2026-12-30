"""The one module that knows the bridge: verbs, capabilities, errors and stale answers."""

from __future__ import annotations

import pytest

from orberad_assistant_chat.bridge import Bridge, map_error
from orberad_assistant_chat.model import ChatError


@pytest.fixture
def bridge(standin) -> Bridge:
    return Bridge(lambda: standin)


def test_the_verbs_and_their_arguments(standin, bridge):
    rows, as_of, stale = bridge.list(archived=False, limit=100)
    assert [r.id for r in rows] == ["chat-1", "chat-2", "chat-3"] and as_of and stale is None
    assert len(bridge.list(archived=True, limit=100)[0]) == 4
    shown = bridge.show("chat-1", limit=2, before=None, fresh=False)
    assert [t.id for t in shown["turns"]] == ["t-5", "t-6"] and shown["next"] == "t-5"
    older = bridge.show("chat-1", limit=40, before=shown["next"], fresh=True)
    assert [t.id for t in older["turns"]][-1] == "t-4" and older["next"] is None
    verb, params, kwargs = standin.calls[-1]
    assert verb == "conv.show" and params == {"id": "chat-1", "limit": 40, "before": "t-5"}
    assert kwargs == {"context_source": "assistant-chat", "ttl": 0}
    assert standin.calls[0][2]["ttl"] == 30 and standin.calls[2][2]["ttl"] == 10


def test_ask_is_detached_and_names_its_source(standin, bridge):
    bridge.list(archived=False, limit=100)
    assert bridge.cached_list()
    answer = bridge.ask("hello", conversation="chat-1", source="cli")
    assert answer == {"accepted": True, "conversation": "chat-1", "turn": "a-0"}
    verb, params, kwargs = standin.calls[-1]
    assert verb == "ask" and params["detach"] is True and params["new"] is False
    assert params["source"] == "cli" and params["conversation"] == "chat-1"
    assert "write" not in kwargs
    assert standin.cached("conv.list ") == []  # the conversations are asked anew
    assert bridge.cached_list()  # but the feed does not lose them meanwhile
    bridge.ask("again", new=True, source="web")
    assert standin.calls[-1][1]["new"] is True
    # the turn `ask` names is the one the conversation then shows
    shown = bridge.show("chat-1", limit=40, before=None, fresh=True)["turns"]
    assert [t.text for t in shown if t.id == answer["turn"]] == ["hello"]


def test_capabilities_and_states(standin, bridge):
    assert bridge.state() == "ok" and bridge.can_list() and bridge.can_ask() and bridge.can_show()
    standin.mode("ask", "unsupported")
    standin.mode("conv.show", "unsupported")
    assert bridge.can_list() and not bridge.can_ask() and not bridge.can_show()
    standin.mode("describe", "fail:upstream")
    assert bridge.state() == "unreachable"
    standin.mode("*", "fail:not_configured")
    assert bridge.state() == "absent"
    assert Bridge(lambda: None).state() == "absent"
    with pytest.raises(ChatError) as error:
        Bridge(lambda: None).list(archived=False, limit=1)
    assert error.value.kind == "not_configured"
    assert Bridge(lambda: None).cached_list() == []


@pytest.mark.parametrize(
    ("kind", "ours"),
    [
        ("not_found", "not_found"),
        ("not_configured", "not_configured"),
        ("unsupported", "unsupported"),
        ("unavailable", "unavailable"),
        ("upstream", "unavailable"),
        ("lock", "unavailable"),
        ("forbidden", "refused"),
        ("usage", "bad_request"),
    ],
)
def test_errors(standin, kind, ours):
    error = standin.Error(kind, "said by the program\nwith a token=abcdef123456")
    found = map_error(error)
    assert found.kind == ours
    assert "abcdef123456" not in found.message
    assert ("said by the program" in found.message) == (kind in ("forbidden", "usage"))


def test_a_stale_answer_says_so(standin, bridge):
    bridge.list(archived=False, limit=100)
    standin.mode("conv.list", "fail:upstream")
    rows, _, stale = bridge.list(archived=False, limit=100)
    assert rows and stale["error"] == "upstream" and stale["since"]
