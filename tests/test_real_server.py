"""The plugin on a real server: real backend, real command-bridge with its fake program, real tmux
and the fake agent. Core's refs, its journal and its event stream are real."""

from __future__ import annotations

from pathlib import Path

import pytest
from orberad.agents import records
from orberad.testing import plugins, web

from process_helpers import orberad, wait_for

ROOT = Path(__file__).resolve().parents[1]
BASE = "/api/x/assistant-chat/"


@pytest.fixture
def server(bridge_tree, real_tmux_bin, request, tmp_path, monkeypatch):
    fake = request.getfixturevalue("fake_bridge")  # there only with the bridge
    fake.area("conv", "orberad_assistant_chat.testing.fake_conv")
    home = plugins.home_with([ROOT, bridge_tree], tmp_path / "orberad-server")
    fake.write_config(home)
    env = {"ORBERAD_HOME": str(home)}
    monkeypatch.setenv("ORBERAD_HOME", str(home))
    with web.ServerProcess(env=env) as running:
        running.http = web.pair(running.url, running.pair_link)
        running.env, running.home, running.fake = env, home, fake
        try:
            yield running
        finally:
            records.context().tmux().kill_server()


def test_the_assistant_on_a_real_server(server, tmp_path):
    http = server.http

    def get(path: str, status: int = 200) -> dict:
        reply = http.get(BASE + path)
        assert reply.status == status, (path, reply.status, reply.body, server.stderr)
        return reply.json()

    def post(path: str, body: dict, status: int = 200) -> dict:
        reply = http.post(BASE + path, body)
        assert reply.status == status, (path, reply.status, reply.body, server.stderr)
        return reply.json()

    # list and open
    assert [c["id"] for c in get("conversations")["conversations"]] == [
        "chat-1",
        "chat-2",
        "chat-3",
    ]
    assert len(get("conversations/chat-1")["turns"]) == 6

    # send, and see the reply arrive
    post("conversations/chat-1/send", {"text": "is it building", "via": "click"})

    def replied():
        turns = get("conversations/chat-1?fresh=1")["turns"]
        return turns if turns[-1]["text"] == "echo: is it building" else None

    assert wait_for(replied)[-2]["text"] == "is it building"

    # a new conversation
    made = post("new", {"text": "order the cables", "via": "click"})
    assert made["conversation"] == "c-1"
    wait_for(lambda: len(get("conversations/c-1?fresh=1")["turns"]) == 2)

    # an agent linked by ref, then discussed
    work: Path = tmp_path / "work"
    work.mkdir()
    done = orberad(
        server.env,
        "new",
        "-k",
        "fake",
        "-C",
        str(work),
        "--name",
        "bulb-order",
        "--ref",
        "assistant-chat=c-1",
        "hello",
    )
    assert done.returncode == 0, done.stderr

    def linked():
        rows = get("conversations")["conversations"]
        return next(c for c in rows if c["id"] == "c-1")["agents"] or None

    [chip] = wait_for(linked)
    assert chip["name"] == "bulb-order"
    assert get("conversations/c-1")["agents"][0]["ref"] == chip["ref"]
    post("discuss", {"agent": chip["ref"], "text": "how is it going?", "via": "click"})
    ask = [c for c in server.fake.calls() if c["verb"] == "ask"][-1]["request"]["params"]
    [item] = ask["context"]
    assert item["label"] == chip["ref"] and "bulb-order" in item["text"]

    # a notice from the command line is in Updates; marking it seen counts for every device
    done = orberad(server.env, "assistant-chat", "notice", "--title", "Build finished")
    assert done.returncode == 0, done.stderr
    feed = get("feed")
    [notice] = [i for i in feed["items"] if i["src"] == "notices"]
    assert notice["title"] == "Build finished" and not notice["seen"]
    other = web.pair(server.url, http.post("/api/pair", {"via": "click"}).json()["link"])
    assert other.get(BASE + "feed").json()["unseen"] == feed["unseen"]
    after = post("feed/seen", {"ids": [notice["id"]]})["unseen"]
    assert after == feed["unseen"] - 1
    assert other.get(BASE + "feed").json()["unseen"] == after

    inside = orberad(
        {**server.env, "ORBERAD_AGENT": chip["ref"].split("/")[1]}, "assistant-chat", "ls"
    )
    assert inside.returncode == 3 and "release" not in inside.stdout.lower()

    # the journal and the audit log hold ids and numbers, never a text
    state = server.home / "state"
    kept = [
        f
        for f in state.rglob("*")
        if f.is_file()
        and ("journal" in f.parts[-2] or "audit" in f.name)
        and "plugins" not in f.parts
    ]
    written = server.stderr + "".join(f.read_text(errors="replace") for f in kept)
    assert "assistant-chat.sent" in written and "assistant-chat.send" in written
    for private in ("is it building", "order the cables", "Build finished", "how is it going"):
        assert private not in written, private
