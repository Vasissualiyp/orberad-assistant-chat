"""The feed: sources merged, one seen state, late and failing sources, notices."""

from __future__ import annotations

import threading

import pytest

from orberad_assistant_chat.feed import NOTICES_MAX, SEEN_IDS, iso
from orberad_assistant_chat.model import ChatError, epoch
from orberad_assistant_chat.testing.data import NOW as NOW_TEXT

NOW = epoch(NOW_TEXT)


class Source:
    def __init__(self, ident, rows=(), *, fail=False, hold=None):
        self.id = ident
        self.label = ident.title()
        self.rows, self.fail, self.hold = list(rows), fail, hold

    def items(self, since, limit):
        if self.hold:
            self.hold.wait(30)
        if self.fail:
            raise RuntimeError("down")
        return self.rows


def row(ident, ago=60, **more):
    return {"id": ident, "ts": iso(NOW - ago), "title": f"item {ident}", **more}


def read(world, since=86400, **more):
    return world.feed.read(since=NOW - since, **more)


def test_sources_are_merged_newest_first_and_deduped(world):
    world.extra += [
        Source("one", [row("a", 300), row("b", 100), {"id": "bad"}]),
        Source("two", [row("c", 200), row("a", 10)]),
    ]
    found = read(world)
    assert [(i["id"], i["src"]) for i in found["items"]] == [
        ("b", "one"),
        ("c", "two"),
        ("a", "one"),
    ]
    assert found["unseen"] == 3 and found["partial"] == []
    assert [s["id"] for s in found["sources"]] == ["notices", "assistant", "one", "two"]
    only = read(world, src=("two",))
    assert [i["id"] for i in only["items"]] == ["c"] and only["unseen"] == 3
    assert len(read(world, limit=1)["items"]) == 1


def test_the_window_and_the_unseen_count(world):
    world.extra.append(Source("one", [row("old", 3 * 86400), row("new", 60)]))
    assert [i["id"] for i in read(world)["items"]] == ["new"]
    week = read(world, since=7 * 86400)
    assert len(week["items"]) == 2 and week["unseen"] == 1
    assert read(world, since=60 * 60)["unseen"] == 1


def test_two_reads_at_once_both_get_every_source(world):
    hold = threading.Event()
    world.extra.append(Source("one", [row("a")], hold=hold))
    found: list = []
    readers = [threading.Thread(target=lambda: found.append(read(world))) for _ in range(2)]
    for reader in readers:
        reader.start()
    hold.set()
    for reader in readers:
        reader.join(10)
    assert [[i["id"] for i in f["items"]] for f in found] == [["a"], ["a"]]


def test_a_failing_and_a_slow_source_are_left_out(world, monkeypatch):
    monkeypatch.setattr("orberad_assistant_chat.feed.SOURCE_TIMEOUT_S", 0.3)
    hold = threading.Event()
    world.extra += [
        Source("broken", [row("x")], fail=True),
        Source("slow", [row("y")], hold=hold),
        Source("fine", [row("z")]),
    ]
    try:
        found = read(world)
        assert sorted(found["partial"]) == ["broken", "slow"]
        assert [i["id"] for i in found["items"]] == ["z"]
        # still running: not asked a second time, and nobody waits for it again
        again = read(world)
        assert "slow" in again["partial"]
    finally:
        hold.set()


def test_seen_by_id_and_by_time(world):
    world.extra.append(Source("one", [row("a", 300), row("b", 200), row("c", 100)]))
    assert world.feed.mark(ids=["b"]) == {"unseen": 2}
    assert [i["seen"] for i in read(world)["items"]] == [False, True, False]
    assert world.feed.mark(upto=iso(NOW - 250)) == {"unseen": 1}
    assert world.feed.mark(upto=iso(NOW - 900)) == {"unseen": 1}  # never back
    assert world.events("assistant-chat.feed") == [{"unseen": 2}, {"unseen": 1}, {"unseen": 1}]
    for bad in (dict(ids="b"), dict(ids=[1]), dict(ids=["x"] * 501), dict(upto="soon")):
        with pytest.raises(ChatError):
            world.feed.mark(**bad)


def test_marking_seen_by_time_stops_at_now(world):
    """An item dated ahead of the clock does not make what comes later count as seen."""
    ahead = Source("ahead", [row("future", -3600)])
    world.extra.append(ahead)
    first = read(world)["items"]
    assert [i["id"] for i in first] == ["future"]
    world.feed.mark(upto=first[0]["ts"], ids=["future"])
    world.clock.advance(60)
    ahead.rows.append({"id": "later", "ts": iso(NOW + 30), "title": "posted later"})
    found = {i["id"]: i["seen"] for i in read(world)["items"]}
    assert found == {"future": True, "later": False}


def test_the_ledger_keeps_the_newest_ids(world):
    ids = [f"one:{n}" for n in range(SEEN_IDS)]
    world.feed.mark(ids=ids)
    world.feed.mark(ids=["one:last"])
    _, kept = world.feed._ledger.read()
    assert len(kept) == SEEN_IDS and "one:last" in kept and "one:0" not in kept


def test_notices_are_redacted_capped_and_announced_without_text(world):
    token = "ghp_" + "Q7" * 20
    item = world.feed.notice(
        title=f"key {token}\nnow " + "t" * 300,
        text="x" * 490 + " " + token,
        tone="warn",
        ref="box1/k",
        route="x/schedules",
    )
    assert token not in item.title + item.text and len(item.title) <= 120 and len(item.text) <= 500
    assert item.id.startswith("notices:") and "\n" not in item.title
    assert world.events("assistant-chat.feed") == [{"unseen": 1}]
    [found] = read(world)["items"]
    assert (found["src"], found["tone"], found["ref"]) == ("notices", "warn", "box1/k")
    for bad in (
        dict(title=" "),
        dict(title="t", tone="loud"),
        dict(title="t", ref="no-slash"),
        dict(title="t", route="/etc"),
    ):
        with pytest.raises(ChatError):
            world.feed.notice(**bad)


def test_old_and_surplus_notices_are_dropped(world):
    world.clock.advance(-15 * 86400)
    world.feed.notices.put(title="ancient")
    world.clock.advance(15 * 86400)
    assert world.feed.notices.items(0, 10) == []
    for n in range(NOTICES_MAX + 5):
        world.feed.notices.put(title=f"n{n}")
    rows = world.feed.notices.items(0, 1000)
    assert len(rows) == NOTICES_MAX and rows[0]["title"] == f"n{NOTICES_MAX + 4}"


def test_replies_come_from_the_held_list_and_start_nothing(world):
    assert read(world)["items"] == [] and world.client.calls == []
    world.conversations.list(archived=True)
    calls = len(world.client.calls)
    items = read(world, since=30 * 86400)["items"]
    # "Notes on the backup" ends with the person's own words: no news
    assert [i["title"] for i in items] == ["New in Release checklist", "New in Odd reply"]
    assert items[0]["id"] == "assistant:chat-1:2030-06-01T11:58:00+00:00"
    assert items[0]["route"] == "x/assistant/chat-1"
    assert len(world.client.calls) == calls
    world.settings["replies_in_feed"] = False
    assert read(world)["items"] == []


def test_a_short_list_somebody_asks_for_takes_no_reply_away(world):
    world.conversations.list()
    before = [i["id"] for i in read(world, since=30 * 86400)["items"]]
    assert len(before) == 2
    assert len(world.conversations.list(limit=1)["conversations"]) == 1
    assert [i["id"] for i in read(world, since=30 * 86400)["items"]] == before


class _Held:
    def __init__(self, rows):
        self.rows = rows

    def cached_list(self):
        return self.rows


def test_what_the_person_wrote_is_never_news():
    from orberad_assistant_chat.feedsources import RepliesSource
    from orberad_assistant_chat.model import conversation_from

    def conv(ident, last_role=None, minute=58):
        found = {"id": ident, "title": ident, "updated": f"2030-06-01T11:{minute}:00+00:00"}
        return conversation_from(found | ({"last_role": last_role} if last_role else {}))

    rows = [conv("mine", "user"), conv("answered", "assistant"), conv("old-source"), conv("sent")]
    waiting = frozenset({"sent"})
    source = RepliesSource(_Held(rows), lambda: True, lambda: waiting)
    assert [i["route"] for i in source.items(0, 10)] == [
        "x/assistant/answered",
        "x/assistant/old-source",
    ]
    waiting = frozenset()
    assert len(source.items(0, 10)) == 3, "once the reply is in, it is news"


def test_notices_can_be_turned_off(world):
    world.feed.notice(title="one")
    world.settings["notices"] = False
    assert read(world)["items"] == []
    world.feed._accepts_notices = False
    with pytest.raises(ChatError) as error:
        world.feed.notice(title="two")
    assert error.value.kind == "refused"
