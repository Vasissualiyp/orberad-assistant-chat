"""What core's plugin check says, what the plugin registers, how it meets its neighbours, and its
settings."""

from __future__ import annotations

import json
import os
import re
from pathlib import Path

import pytest
from orberad.testing import plugins, web

from orberad_assistant_chat.settings import SCHEMA, values
from orberad_assistant_chat.testing.fake_conv import REPLY_ENV
from process_helpers import orberad, wait_for

ROOT = Path(__file__).resolve().parents[1]
STANDIN = "orberad_assistant_chat.testing.standin:STANDIN"


def test_the_manifest_and_the_tree():
    assert plugins.contract(ROOT) == []


def bridge_config(fake) -> str:
    """The bridge's program gets a reduced environment: what a test says for the fake area goes
    into the plugin's config."""
    fake.env[REPLY_ENV] = os.environ[REPLY_ENV]
    return fake.config_toml()


def boot(tmp_path, monkeypatch, *, trees=(ROOT,), standin=STANDIN, config=""):
    home = plugins.home_with(list(trees), tmp_path / "boot")
    if config:
        (home / "config" / "config.toml").write_text(config)
    if standin:
        monkeypatch.setenv("ORBERAD_CONTRIB", standin)
    return plugins.boot_with(list(trees), home=home)


def status(booted) -> dict:
    return {e.id: e.status for e in booted.report}


def test_what_is_registered(tmp_path, monkeypatch):
    booted = boot(tmp_path, monkeypatch)
    assert status(booted)["assistant-chat"] == "ok", booted.report
    points = booted.points
    assert [s.id for s in points.items("assistant-chat.feed_sources")] == ["notices", "assistant"]
    for service in ("assistant-chat.conversations", "assistant-chat.feed"):
        assert booted.services.version(service) == "1.0"
    routes = [r for r in points.items("core.routes") if "/x/assistant-chat/" in r.path]
    assert len(routes) == 8 and all(r.policy.role == "owner" for r in routes)
    writes = [r for r in routes if r.path.endswith(("send", "new", "discuss"))]
    assert len(writes) == 3
    assert all(r.policy.human and r.policy.rate == "assistant-chat-send" for r in writes)
    assert all(r.policy.audit is None for r in routes)
    [command] = [c for c in points.items("core.cli") if c.name == "assistant-chat"]
    assert command.inside_agent == "refuse"
    assert not [t for t in points.items("core.mcp_tools") if "assistant" in t.name]


def test_without_the_bridge_the_feed_still_works(tmp_path, monkeypatch):
    booted = boot(tmp_path, monkeypatch, standin="")
    assert status(booted)["assistant-chat"] == "ok"
    conversations = booted.services.require("assistant-chat.conversations")
    assert conversations.status()["source"] is None
    feed = booted.services.require("assistant-chat.feed")
    feed.notice(title="still here")
    assert [i["title"] for i in feed.read(since=0)["items"]] == ["still here"]


GIVER = """
class Source:
    id = "feed-test"
    label = "Test"

    def items(self, since, limit):
        return [{"id": f"feed-test:{n}", "ts": "2030-06-01T1%d:00:00+00:00" % n,
                 "title": f"item {n}"} for n in (0, 1)]


class Plugin:
    id = owner = "feed-test"
    optional = ("assistant-chat",)

    def register(self, api):
        api.points.contribute("assistant-chat.feed_sources", Source())
"""


def giver(tmp_path) -> Path:
    """A plugin that only uses this one when it is there."""
    tree = plugins.make_tree(tmp_path / "giver", "feed-test", body=GIVER)
    manifest = tree / "plugin.toml"
    text = manifest.read_text("utf-8")
    line = 'assistant-chat = ">=0.1,<1"\n'
    found = "[optional]\n" in text
    text = (
        text.replace("[optional]\n", "[optional]\n" + line)
        if found
        else (text + "\n[optional]\n" + line)
    )
    manifest.write_text(text, "utf-8")
    return tree


def test_another_plugin_adds_to_the_feed(tmp_path, monkeypatch):
    other = giver(tmp_path)
    booted = boot(tmp_path, monkeypatch, trees=(other, ROOT))
    assert status(booted)["feed-test"] == "ok", booted.report
    found = booted.services.require("assistant-chat.feed").read(since=0)
    assert [(i["id"], i["src"]) for i in found["items"]] == [
        ("feed-test:1", "feed-test"),
        ("feed-test:0", "feed-test"),
    ]


def test_the_contributor_boots_without_this_plugin(tmp_path, monkeypatch):
    other = giver(tmp_path)
    booted = boot(tmp_path, monkeypatch, trees=(other,))
    assert status(booted)["feed-test"] == "ok", booted.report


def test_with_the_real_bridge(tmp_path, monkeypatch, bridge_tree, request):
    monkeypatch.setenv("ORBERAD_ASSISTANT_CHAT_FAKE_REPLY_S", "0.5")
    fake = request.getfixturevalue("fake_bridge")
    fake.area("conv", "orberad_assistant_chat.testing.fake_conv")
    booted = boot(
        tmp_path,
        monkeypatch,
        trees=(ROOT, bridge_tree),
        standin="",
        config=bridge_config(fake),
    )
    conversations = booted.services.require("assistant-chat.conversations")
    assert len(conversations.list(archived=True)["conversations"]) == 4
    made = conversations.new("hello", source="cli")
    assert made["conversation"] == "c-1" and made["accepted"]
    [ask] = [c for c in fake.calls() if c["verb"] == "ask"]
    params = ask["request"]["params"]
    assert params["detach"] is True and params["new"] is True and params["source"] == "cli"
    # the reply comes a moment later, as a real assistant's does

    def both() -> list[str] | None:
        turns = conversations.show("c-1", fresh=True)["turns"]
        return [t["text"] for t in turns] if len(turns) == 2 else None

    assert wait_for(both) == ["hello", "echo: hello"]
    fake.hide("ask")
    booted.services.require("command-bridge.client").describe(refresh=True)
    assert conversations.status()["can_ask"] is False


def test_a_reply_reaches_the_list_and_the_feed_by_itself(
    tmp_path, monkeypatch, bridge_tree, request
):
    """What the person wrote is never news. The list read between their turn and the reply is not
    kept: once the reply is in, the list, its snippet and count, and the feed show it, and the pages
    are told, with nobody asking again."""
    monkeypatch.setenv("ORBERAD_ASSISTANT_CHAT_FAKE_REPLY_S", "2")
    fake = request.getfixturevalue("fake_bridge")
    fake.area("conv", "orberad_assistant_chat.testing.fake_conv")
    booted = boot(
        tmp_path,
        monkeypatch,
        trees=(ROOT, bridge_tree),
        standin="",
        config=bridge_config(fake),
    )
    conversations = booted.services.require("assistant-chat.conversations")
    feed = booted.services.require("assistant-chat.feed")

    def told() -> int:
        found = (tmp_path / "boot" / "state" / "journal").rglob("*")
        lines = [ln for f in found if f.is_file() for ln in f.read_text("utf-8").splitlines()]
        return sum('"assistant-chat.feed"' in ln for ln in lines)

    def row() -> dict:
        return next(r for r in conversations.list()["conversations"] if r["id"] == "chat-1")

    def chat_items() -> list[dict]:
        found = feed.read(since=0, limit=500)["items"]
        return [i for i in found if i["src"] == "assistant" and i["route"].endswith("/chat-1")]

    before = row()["turns"]
    mine = "who runs the nightly checks?"
    conversations.say("chat-1", mine, source="web")
    waiting = row()  # read between the turn and the reply
    assert waiting["turns"] == before + 1 and waiting["snippet"] == mine
    assert all(mine not in (i.get("text") or "") for i in feed.read(since=0)["items"])
    got = wait_for(lambda: found if (found := row())["turns"] == before + 2 else None, 12)
    assert got["snippet"] == f"echo: {mine}"
    newest = chat_items()[0]
    assert newest["text"] == f"echo: {mine}" and not newest["seen"]
    # the kept list is read again first, the pages are told after it: they hear of the reply
    wait_for(told)
    # the command line of another process reads the same kept list
    shown = orberad({"ORBERAD_HOME": str(tmp_path / "boot")}, "assistant-chat", "ls")
    assert shown.returncode == 0, shown.stderr
    [line] = [ln for ln in shown.stdout.splitlines() if ln.startswith("chat-1 ")]
    assert line.endswith(f"{before + 2} turns"), line


def test_with_the_schedules_plugin(tmp_path, monkeypatch, bridge_tree, schedules_tree, request):
    """Its failed runs stand in the one feed, beside the replies."""
    fake = request.getfixturevalue("fake_bridge")
    fake.area("conv", "orberad_assistant_chat.testing.fake_conv")
    fake.area("schedules", "orberad_schedules.testing.fake_schedules")
    fake.area("switch", "orberad_schedules.testing.fake_switch")
    booted = boot(
        tmp_path,
        monkeypatch,
        trees=(ROOT, bridge_tree, schedules_tree),
        standin="",
        config=bridge_config(fake),
    )
    assert status(booted)["schedules"] == "ok", booted.report
    booted.services.require("assistant-chat.conversations").list()
    feed = booted.services.require("assistant-chat.feed")

    def answered():
        found = feed.read(since=0, limit=500)
        return found if any(i["src"] == "schedules" for i in found["items"]) else None

    found = wait_for(answered)
    assert [s["id"] for s in found["sources"]] == ["notices", "assistant", "schedules"]
    assert found["partial"] == []
    runs = [i for i in found["items"] if i["src"] == "schedules"]
    assert any(i["tone"] == "error" for i in runs), runs
    assert all(i["route"] == "x/schedules" for i in runs)


def test_the_settings_are_web_settings_that_count_from_the_next_start():
    assert set(SCHEMA["properties"]) == {"replies_in_feed", "notices"}
    assert all(rule["x-restart"] for rule in SCHEMA["properties"].values())
    assert not any(rule.get("x-file-only") for rule in SCHEMA["properties"].values())
    assert values({}) == {"replies_in_feed": True, "notices": True}
    assert values({"notices": False, "replies_in_feed": "no"}) == {
        "replies_in_feed": True,
        "notices": False,
    }


@pytest.mark.parametrize("args", [("--fixture",), ()], ids=["fixture", "real"])
def test_the_web_may_save_both_settings_and_nothing_else(tmp_path, args):
    home = plugins.home_with(ROOT, tmp_path / "settings")
    env = {"ORBERAD_HOME": str(home), "ORBERAD_CONTRIB": STANDIN, "PYTHONPATH": str(ROOT / "src")}
    with web.ServerProcess(*args, env=env) as server:
        http = web.pair(server.url, server.pair_link)

        def save(found: dict) -> int:
            body = {"via": "click", "owner": "assistant-chat", "values": found}
            return http.post("/api/settings", body).status

        assert save({"notices": False, "replies_in_feed": False}) == 200
        assert save({"command": ["x"]}) == 400


def test_the_readme_names_every_setting_and_its_pictures_are_there():
    text = (ROOT / "README.md").read_text("utf-8")
    assert not [key for key in SCHEMA["properties"] if f"| `{key}` |" not in text]
    pictures = re.findall(r"docs/screenshots/[a-z-]+\.png", text)
    assert pictures and all((ROOT / name).is_file() for name in pictures)


def test_the_browser_code_is_whole(tmp_path, monkeypatch):
    """The bundle core serves names files that are there, and every import of them too."""
    booted = boot(tmp_path, monkeypatch)
    [bundle] = [b for b in booted.points.items("core.assets") if b.owner == "assistant-chat"]
    static = Path(bundle.directory)
    assert all((static / name).is_file() for name in (*bundle.entries, *bundle.css))
    for script in static.rglob("*.js"):
        for target in re.findall(r"(?:from |import\()'(\.[^']+)'", script.read_text("utf-8")):
            assert (script.parent / target).is_file(), (script.name, target)


def test_no_text_reaches_the_live_frame(tmp_path, monkeypatch):
    booted = boot(tmp_path, monkeypatch)
    [event] = [e for e in booted.points.items("core.sse_events") if e.name == "assistant-chat.feed"]
    assert event.role == "owner"
    from types import SimpleNamespace

    frame = event.project(SimpleNamespace(data={"unseen": 2, "title": "secret"}))
    assert json.dumps(frame) == '{"unseen": 2}'
