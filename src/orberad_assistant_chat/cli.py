"""The command `orberad assistant-chat`. Core refuses all of it inside an agent."""

from __future__ import annotations

import argparse
import json
import sys
import time
from typing import Any, TextIO

from .model import TEXT_MAX, TONES, ChatError, epoch, parse_time

EXIT = {"bad_request": 2, "not_found": 4, "refused": 3, "unsupported": 3, "not_configured": 3}
SOURCE = "cli"


def _age(value: str, now: float) -> str:
    ts = epoch(value)
    if ts is None:
        return ""
    s = max(0, now - ts)
    if s >= 86400:
        return f"{int(s // 86400)}d"
    return f"{int(s // 3600)}h" if s >= 3600 else f"{int(s // 60)}m"


def _clock(value: str, shape: str) -> str:
    ts = epoch(value)
    return time.strftime(shape, time.localtime(ts)) if ts is not None else "?"


def text_ls(data: dict, now: float) -> str:
    if data.get("source") is None:
        return data.get("why", "")
    if not data.get("can_list", True):
        return "your assistant does not list its conversations"
    rows = []
    for c in data["conversations"]:
        chips = " ".join(a["name"] for a in c["agents"])
        rows.append(
            f"{c['id']:<20} {(c['title'] or 'Untitled')[:40]:<40} {c['channel']:<8} "
            f"{_age(c['updated'], now):>4} {c['turns']:>4} turns"
            + (f"  [{chips}]" if chips else "")
        )
    if data.get("stale"):
        rows.append("(out of date)")
    return "\n".join(rows) or "no conversations"


def text_show(data: dict) -> str:
    rows = []
    for turn in data["turns"]:
        who = "you" if turn["role"] == "user" else "assistant"
        rows.append(f"{who} {_clock(turn['ts'], '%H:%M')} | {turn['text']}")
        if turn["actions"]:
            rows.append("  ⚙ " + ", ".join(f"{a['name']} {a['status']}" for a in turn["actions"]))
    if data.get("stale"):
        rows.append("(out of date)")
    return "\n".join(rows) or "no messages"


def text_feed(data: dict) -> str:
    rows = [
        f"{_clock(i['ts'], '%m-%d %H:%M')} {'·' if i['seen'] else '●'} [{i['src']}] {i['title']}"
        + (f"  ({i['ref']})" if i["ref"] else "")
        for i in data["items"]
    ]
    if data["partial"]:
        rows.append(f"(not answering: {', '.join(data['partial'])})")
    return "\n".join(rows) or "the feed is empty"


def _stdin_or(value: str) -> str:
    if value != "-":
        return value
    return sys.stdin.read(TEXT_MAX * 2 + 1)


class Command:
    def configure(self, parser: argparse.ArgumentParser) -> None:
        parser.add_argument("--json", action="store_true", default=argparse.SUPPRESS)
        subs = parser.add_subparsers(dest="action")

        def add(name: str, help: str) -> argparse.ArgumentParser:
            found = subs.add_parser(name, help=help)
            found.add_argument("--json", action="store_true", default=argparse.SUPPRESS)
            return found

        add("ls", "your conversations").add_argument("--archived", action="store_true")
        found = add("show", "one conversation")
        found.add_argument("id")
        found.add_argument("-n", type=int, default=40, dest="limit")
        found = add("say", "write in a conversation; - reads standard input")
        found.add_argument("id")
        found.add_argument("text")
        add("new", "start a conversation; - reads standard input").add_argument("text")
        found = add("feed", "what happened outside the agents")
        found.add_argument("--since", default="1d")
        found.add_argument("--src", default="")
        found.add_argument("seen", nargs="?", choices=("seen",), help="mark items seen")
        found.add_argument("ids", nargs="*")
        found.add_argument("--all", action="store_true")
        found = add("notice", "post an item into the feed")
        found.add_argument("--title", required=True)
        found.add_argument("--text", default="", help="- reads standard input")
        found.add_argument("--tone", default="info", choices=TONES)
        found.add_argument("--ref", help="an agent, host/key")
        found.add_argument("--route", help="a page of the app, for example x/schedules")

    def run(self, args: argparse.Namespace, out: TextIO) -> int:
        json_wanted = getattr(args, "json", False)
        try:
            answer, text = _run(args)
        except ChatError as error:
            if json_wanted:
                print(json.dumps({"error": error.message, "code": error.kind}), file=sys.stderr)
            else:
                print(f"orberad assistant-chat: {error.message}", file=sys.stderr)
            return EXIT.get(error.kind, 1)
        print(json.dumps(answer, ensure_ascii=False) if json_wanted else text, file=out)
        return 0


def _sent(answer: dict) -> tuple[dict, str]:
    where = answer.get("conversation")
    return answer, f"sent ({where})" if where else "sent"


def _feed(args: argparse.Namespace, feed: Any) -> tuple[dict, str]:
    since = parse_time(args.since) or 0
    src = tuple(s for s in args.src.split(",") if s)
    if not args.seen:
        if args.ids or args.all:
            raise ChatError("bad_request", "did you mean `feed seen`?")
        data = feed.read(since=since, src=src)
        return data, text_feed(data)
    if args.all == bool(args.ids):
        raise ChatError("bad_request", "feed seen: give item ids or --all")
    if args.all:
        items = feed.read(since=since, src=src, limit=500)["items"]
        newest = max((i["ts"] for i in items), key=lambda t: epoch(t) or 0, default=None)
        unseen = [i["id"] for i in items if not i["seen"]][:500]
        done = feed.mark(ids=unseen, upto=newest)
    else:
        done = feed.mark(ids=args.ids)
    return done, f"{done['unseen']} unseen"


def _run(args: argparse.Namespace) -> tuple[Any, str]:
    services = args.booted.services
    conversations = services.require("assistant-chat.conversations")
    action = args.action or "ls"
    if action == "ls":
        archived = getattr(args, "archived", False)
        data = conversations.list(archived=archived)
        return data, text_ls(data, time.time())
    if action == "show":
        data = conversations.show(args.id, limit=max(1, min(args.limit, 200)), fresh=True)
        return data, text_show(data)
    if action == "say":
        return _sent(conversations.say(args.id, _stdin_or(args.text), source=SOURCE))
    if action == "new":
        return _sent(conversations.new(_stdin_or(args.text), source=SOURCE))
    feed = services.require("assistant-chat.feed")
    if action == "feed":
        return _feed(args, feed)
    item = feed.notice(
        title=args.title,
        text=_stdin_or(args.text),
        tone=args.tone,
        ref=args.ref,
        route=args.route,
    )
    return {"id": item.id}, f"posted {item.id}"


COMMAND = Command()
