"""Shared by all tests: core's isolation, where the sibling plugins are, a stand-in bridge and the
plugin's services over it. A fresh clone needs core (with its dev extra) and no PYTHONPATH."""

from __future__ import annotations

import os
import sys
from dataclasses import dataclass, field
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent


def _checkout(env: str, name: str) -> Path | None:
    """The checkout the environment names, else the one beside this clone."""
    path = Path(os.environ.get(env) or ROOT.parent / name).expanduser().resolve()
    return path if (path / "src").is_dir() else None


BRIDGE = _checkout("ACTL_BRIDGE", "actl-command-bridge")
SCHEDULES = _checkout("ACTL_SCHEDULES", "actl-schedules")
NO_BRIDGE = (
    "This test needs the command-bridge plugin: clone actl-command-bridge beside this clone, "
    "or set ACTL_BRIDGE."
)
NO_SCHEDULES = (
    "This test needs the schedules plugin: clone actl-schedules beside this clone, "
    "or set ACTL_SCHEDULES."
)
sys.path[:0] = [str(t / "src") for t in (ROOT, BRIDGE, SCHEDULES) if t]

pytest_plugins = ["agentctl_core.testing.isolation"]

from agentctl_core.kernel.clock import FakeClock  # noqa: E402 - the path is set above
from agentctl_core.kernel.store import JsonStore  # noqa: E402
from agentctl_core.model.types import Actor, StartSpec  # noqa: E402
from agentctl_core.web.fixture import FixtureBackend  # noqa: E402

from actl_assistant_chat.bridge import Bridge  # noqa: E402
from actl_assistant_chat.conversations import Conversations  # noqa: E402
from actl_assistant_chat.feed import Feed, Ledger, Notices  # noqa: E402
from actl_assistant_chat.feedsources import NoticesSource, RepliesSource  # noqa: E402
from actl_assistant_chat.testing.fake_conv import _epoch  # noqa: E402
from actl_assistant_chat.testing.standin import StandinClient  # noqa: E402

if BRIDGE:
    from actl_command_bridge.testing.pytest_plugin import fake_bridge  # noqa: F401

NOW = _epoch("2030-06-01T12:00:00+00:00")


@pytest.fixture
def bridge_tree() -> Path:
    if BRIDGE is None:
        pytest.skip(NO_BRIDGE)
    return BRIDGE


@pytest.fixture
def schedules_tree() -> Path:
    if SCHEDULES is None:
        pytest.skip(NO_SCHEDULES)
    return SCHEDULES


@pytest.fixture(autouse=True)
def own_records(monkeypatch):
    """Core keeps the records context of the first ACTL_HOME it saw; each test has its own."""
    from agentctl_core.agents import records

    monkeypatch.setattr(records, "_current", None)


@pytest.fixture(autouse=True)
def quick_replies(monkeypatch):
    monkeypatch.setenv("ACTL_ASSISTANT_CHAT_FAKE_REPLY_S", "0")


@pytest.fixture
def standin(tmp_path) -> StandinClient:
    return StandinClient(tmp_path / "standin")


@dataclass
class World:
    conversations: Conversations
    feed: Feed
    client: StandinClient
    backend: FixtureBackend
    clock: FakeClock
    journal: list = field(default_factory=list)
    extra: list = field(default_factory=list)  # more feed sources
    settings: dict = field(default_factory=lambda: {"replies_in_feed": True, "notices": True})

    def linked(self, conv: str, name: str = "") -> str:
        """An agent of the fixture linked to a conversation; returns its ref."""
        spec = StartSpec(
            kind="fake",
            cwd="/home/alice/src/demo-project",
            actor=Actor("cli", human=True),
            name=name or None,
            refs={"assistant-chat": conv},
        )
        return self.backend.start(spec).ref

    def events(self, name: str) -> list[dict]:
        return [data for found, data in self.journal if found == name]


@pytest.fixture
def world(tmp_path, standin) -> World:
    clock = FakeClock(start=NOW)
    journal: list = []

    def record(name, data):
        journal.append((name, data))

    bridge = Bridge(lambda: standin)
    backend = FixtureBackend(seed=0)
    notices = Notices(lambda: JsonStore(tmp_path / "store" / "notices.json"), clock)
    made: list[World] = []
    feed = Feed(
        sources=lambda: (
            NoticesSource(notices, lambda: made[0].settings["notices"]),
            RepliesSource(bridge, lambda: made[0].settings["replies_in_feed"]),
            *made[0].extra,
        ),
        notices=notices,
        ledger=Ledger(lambda: JsonStore(tmp_path / "store" / "seen.json")),
        journal=record,
        clock=clock,
    )
    conversations = Conversations(bridge=bridge, backend=lambda: backend, journal=record)
    made.append(World(conversations, feed, standin, backend, clock, journal))
    return made[0]
