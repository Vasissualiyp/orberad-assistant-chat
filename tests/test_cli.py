"""`orberad assistant-chat` as a person runs it, and refused inside an agent."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from orberad.testing import plugins

from process_helpers import orberad

ROOT = Path(__file__).resolve().parents[1]
STANDIN = "orberad_assistant_chat.testing.standin:STANDIN"


@pytest.fixture
def env(tmp_path):
    home = plugins.home_with(ROOT, tmp_path / "cli")
    return {
        "ORBERAD_HOME": str(home),
        "ORBERAD_CONTRIB": STANDIN,
        "PYTHONPATH": str(ROOT / "src"),
        "ORBERAD_ASSISTANT_CHAT_STANDIN_STATE": str(tmp_path / "standin"),
        "ORBERAD_ASSISTANT_CHAT_FAKE_REPLY_S": "0",
    }


def run(env, *args, code=0, stdin=None):
    done = orberad(env, "assistant-chat", *args) if stdin is None else _piped(env, args, stdin)
    assert done.returncode == code, (args, done.stdout, done.stderr)
    return done


def _piped(env, args, stdin):
    import os
    import subprocess
    import sys

    from orberad.testing import web

    return subprocess.run(
        [sys.executable, "-P", "-c", web.PERSON, "assistant-chat", *args],
        env={**os.environ, **env},
        input=stdin,
        capture_output=True,
        text=True,
        timeout=60,
        check=False,
    )


def test_conversations(env):
    listed = json.loads(run(env, "ls", "--json").stdout)
    assert len(listed["conversations"]) == 3
    assert "Release checklist" in run(env, "ls").stdout
    assert "Cable count" in run(env, "ls", "--archived").stdout
    shown = run(env, "show", "chat-1", "-n", "3").stdout
    assert (
        "assistant " in shown
        and "you " in shown
        and "⚙ calendar.move ok, calendar.lookup ok" in shown
    )
    assert "Changelog" not in run(env, "show", "chat-1").stdout
    run(env, "show", "nothing", code=4)
    run(env, "say", "chat-2", "hi", code=3)
    assert "sent (chat-1)" in run(env, "say", "chat-1", "hi").stdout
    made = json.loads(run(env, "new", "-", "--json", stdin="from a pipe\n").stdout)
    assert made["conversation"] == "c-1"
    run(env, "new", "  ", code=2)
    assert "from a pipe" in run(env, "show", "c-1").stdout


def test_notices_and_the_feed(env):
    posted = json.loads(
        run(env, "notice", "--title", "Report ready", "--tone", "warn", "--json").stdout
    )
    assert posted["id"].startswith("notices:")
    run(env, "notice", "--title", "Second", "--text", "-", stdin="more\n")
    text = run(env, "feed").stdout
    assert "● [notices] Report ready" in text
    assert json.loads(run(env, "feed", "--json").stdout)["unseen"] == 2
    assert "1 unseen" in run(env, "feed", "seen", posted["id"]).stdout
    assert "0 unseen" in run(env, "feed", "seen", "--all").stdout
    assert "· [notices] Second" in run(env, "feed", "--src", "notices").stdout
    run(env, "feed", "seen", code=2)
    run(env, "notice", "--title", "x", "--ref", "nope", code=2)
    run(env, "feed", "--since", "someday", code=2)


def test_notices_turned_off(env):
    config = Path(env["ORBERAD_HOME"]) / "config" / "config.toml"
    with config.open("a") as handle:
        handle.write("\n[plugins.assistant-chat]\nnotices = false\n")
    run(env, "notice", "--title", "x", code=3)


@pytest.mark.parametrize(
    "args", [("ls",), ("show", "chat-1"), ("say", "chat-1", "x"), ("notice", "--title", "x")]
)
def test_everything_is_refused_inside_an_agent(env, args):
    done = run({**env, "ORBERAD_AGENT": "fake-0123456789ab"}, *args, code=3)
    assert "release" not in done.stdout.lower()
    assert not (Path(env["ORBERAD_ASSISTANT_CHAT_STANDIN_STATE"]) / "calls.jsonl").exists()
