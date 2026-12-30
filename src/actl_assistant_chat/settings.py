"""The plugin's settings. Neither names a program, file, host or address, so the web may change
them; both count from the next start."""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from agentctl_core.kernel.contrib import SettingsSchema

SCHEMA: dict[str, Any] = {
    "type": "object",
    "title": "Assistant chat",
    "additionalProperties": False,
    "properties": {
        "replies_in_feed": {
            "type": "boolean",
            "default": True,
            "description": "Show new replies of your assistant in the Updates tab",
            "x-restart": True,
        },
        "notices": {
            "type": "boolean",
            "default": True,
            "description": "Accept notices posted with `actl assistant-chat notice`",
            "x-restart": True,
        },
    },
}


def contribution() -> SettingsSchema:
    return SettingsSchema(owner="assistant-chat", scope="server", schema=SCHEMA)


def values(view: Mapping[str, Any]) -> dict[str, bool]:
    out = {}
    for key, rule in SCHEMA["properties"].items():
        found = view.get(key)
        out[key] = found if isinstance(found, bool) else rule["default"]
    return out
