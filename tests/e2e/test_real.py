"""The browser on a real server: real backend, real command-bridge with its fake program, real tmux
and the fake agent. A conversation on two devices, and an agent linked by ref."""

from __future__ import annotations

from pathlib import Path

import pytest
import ui
from orberad.agents import records
from orberad.testing import plugins, web
from playwright.sync_api import expect

from process_helpers import orberad

ROOT = Path(__file__).resolve().parents[2]


@pytest.fixture
def real(bridge_tree, real_tmux_bin, request, tmp_path, monkeypatch):
    fake = request.getfixturevalue("fake_bridge")  # there only with the bridge
    fake.area("conv", "orberad_assistant_chat.testing.fake_conv")
    monkeypatch.setenv("ORBERAD_ASSISTANT_CHAT_FAKE_NOW", "real")
    fake.env["ORBERAD_ASSISTANT_CHAT_FAKE_NOW"] = "real"
    home = plugins.home_with([ROOT, bridge_tree], tmp_path / "orberad-real")
    fake.write_config(home)
    env = {"ORBERAD_HOME": str(home)}
    monkeypatch.setenv("ORBERAD_HOME", str(home))
    with web.ServerProcess(env=env) as running:
        try:
            running.http = web.pair(running.url, running.pair_link)
            running.env = env
            yield running
        finally:
            records.context().tmux().kill_server()


def link(server) -> str:
    return server.http.post("/api/pair", {"via": "click"}).json()["link"]


def test_a_conversation_two_devices_and_a_linked_agent(real, tmp_path):
    work = tmp_path / "work"
    work.mkdir()
    with ui.opened(link(real), ui.DESKTOP) as page, ui.opened(link(real), ui.PHONE) as phone:
        ui.assistant(page, real.url)
        expect(ui.rows(page)).to_have_count(3)
        ui.rows(page).filter(has_text="Release checklist").locator(".ac-open").click()
        expect(ui.turns(page)).to_have_count(6)
        ui.box(page).fill("is it building")
        ui.box(page).press("Control+Enter")
        expect(ui.turns(page).last).to_contain_text("echo: is it building", timeout=15_000)

        page.get_by_test_id("ac-new").click()
        page.get_by_test_id("ac-sheet-input").fill("order the cables")
        page.get_by_test_id("ac-sheet-send").click()
        expect(ui.turns(page).last).to_contain_text("echo: order the cables", timeout=15_000)

        ref = "assistant-chat=c-1"
        done = orberad(
            real.env,
            "new",
            "-k",
            "fake",
            "-C",
            str(work),
            "--name",
            "bulb-order",
            "--ref",
            ref,
            "x",
        )
        assert done.returncode == 0, done.stderr
        chip = page.locator(".ac-head").get_by_test_id("ac-agent")
        expect(chip).to_have_text("bulb-order", timeout=15_000)

        ui.assistant(phone, real.url)
        tab, other = (p.get_by_test_id("ac-tab-updates") for p in (page, phone))
        done = orberad(real.env, "assistant-chat", "notice", "--title", "Build finished")
        assert done.returncode == 0, done.stderr
        tab.click()
        notice = ui.items(page).filter(has_text="Build finished")
        expect(notice).to_have_count(1, timeout=15_000)
        # both devices count the same: chat-3 and the notice (chat-2 ends with your own words)
        for one in (tab, other):
            expect(one).to_have_text("Updates (2)", timeout=15_000)
        notice.locator(".ac-open").click()
        for one in (tab, other):
            expect(one).to_have_text("Updates (1)", timeout=15_000)

        chip.click()
        expect(page.locator(".ac")).to_be_hidden()
        expect(page.get_by_role("main")).to_contain_text("bulb-order")
