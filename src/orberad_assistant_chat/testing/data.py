"""Made-up conversations and notices for tests and screenshots. Times are around NOW; with
ORBERAD_ASSISTANT_CHAT_FAKE_NOW=real the fakes move them to the present."""

from __future__ import annotations

NOW = "2030-06-01T12:00:00+00:00"

HOSTILE = (
    "<img src=x onerror=alert(1)> and **bold** and a bell\x07\n\n"
    "<script>alert(2)</script>\n"
    "[press here](javascript:alert(3)) or [this](data:text/html,<b>x</b>)\n\n"
    "![a picture](https://example.com/x.png)"
)


def _turn(n: str, minute: str, role: str, text: str, *actions: tuple) -> dict:
    return {
        "id": n,
        "ts": f"2030-06-01T{minute}:00+00:00",
        "role": role,
        "text": text,
        "actions": [{"name": a, "status": "ok", "ms": ms} for a, ms in actions],
    }


def _packets(n: int) -> list[dict]:
    out = []
    for k in range(1, n + 1):
        at = f"2030-04-02T06:{k * 2:02d}"  # k < 30
        out.append(
            {
                "id": f"s-{2 * k + 1}",
                "ts": f"{at}:10+00:00",
                "role": "user",
                "text": f"Packet {k}: who takes it?",
            }
        )
        out.append(
            {
                "id": f"s-{2 * k + 2}",
                "ts": f"{at}:20+00:00",
                "role": "assistant",
                "text": f"alice takes packet {k}.",
            }
        )
    return out


CONVERSATIONS = [
    {"id": "chat-1", "title": "Release checklist", "channel": "chat", "archived": False},
    {"id": "chat-2", "title": "Notes on the backup", "channel": "phone", "readonly": True},
    {"id": "chat-3", "title": "Odd reply", "channel": "chat"},
    {"id": "chat-4", "title": "Cable count in April", "channel": "chat", "archived": True},
]

TURNS = {
    "chat-1": [
        _turn("t-0", "11:49", "context", "Changelog index, 40 entries"),
        _turn("t-1", "11:50", "user", "When is the next release?"),
        _turn(
            "t-2",
            "11:51",
            "assistant",
            "**Thursday at 18:30** is the plan. alice signs off, bob runs the checks.",
            ("calendar.lookup", 140),
        ),
        _turn("t-3", "11:54", "user", "Move it to seven"),
        _turn(
            "t-4",
            "11:55",
            "assistant",
            "Done: the release is now set for 19:00.",
            ("calendar.move", 210),
            ("calendar.lookup", 90),
        ),
        _turn("t-5", "11:57", "user", "Good, thank you"),
        _turn("t-6", "11:58", "assistant", "Any time."),
    ],
    "chat-2": [
        _turn("n-1", "09:08", "user", "Remind me to order printer paper"),
        _turn("n-2", "09:09", "assistant", "Noted for this afternoon.", ("list.append", 80)),
        _turn("n-3", "09:10", "user", "And the old logs"),
    ],
    "chat-3": [
        {"id": "h-1", "ts": "2030-05-31T17:59:00+00:00", "role": "user", "text": "show me markup"},
        {"id": "h-2", "ts": "2030-05-31T18:00:00+00:00", "role": "assistant", "text": HOSTILE},
    ],
    "chat-4": [
        {
            "id": "s-1",
            "ts": "2030-04-02T06:00:00+00:00",
            "role": "user",
            "text": "Who has adapters?",
        },
        {"id": "s-2", "ts": "2030-04-02T06:01:00+00:00", "role": "assistant", "text": "bob does."},
        *_packets(24),  # more than one page: "Older..." shows the first two
    ],
}

NOTICE = {
    "title": "Nightly tests failed",
    "text": "Look at the log before the release.",
    "tone": "warn",
}
