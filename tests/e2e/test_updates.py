"""The Updates tab: the feed, what is seen, and two devices."""

from __future__ import annotations

import ui
from playwright.sync_api import expect

from process_helpers import orberad


def notice(server, *args):
    done = orberad(server.env, "assistant-chat", "notice", *args)
    assert done.returncode == 0, done.stderr


def tab(page):
    return page.get_by_test_id("ac-tab-updates")


def test_updates_and_seen(server, desktop):
    notice(
        server,
        "--title",
        "Nightly tests failed",
        "--text",
        "Look at the log before the release.",
        "--tone",
        "warn",
    )
    ui.assistant(desktop, server.url)
    expect(tab(desktop)).to_have_text("Updates (3)")  # two new replies and the notice
    with ui.opened(server.link(), ui.PHONE) as phone:
        ui.assistant(phone, server.url)
        expect(tab(phone)).to_have_text("Updates (3)")
        tab(desktop).click()
        expect(ui.items(desktop)).to_have_count(3)
        first = ui.items(desktop).first
        expect(first).to_contain_text("Nightly tests failed")
        expect(first).to_contain_text("Warning")
        expect(first.locator(".ac-badge")).to_have_text("N")
        expect(ui.items(desktop).nth(1).locator(".ac-badge")).to_have_text("A")
        ui.shot(desktop, "updates-light")
        first.locator(".ac-open").click()
        expect(tab(desktop)).to_have_text("Updates (2)")
        expect(tab(phone)).to_have_text("Updates (2)")  # the other device, over the live stream
        # the chips show one source
        desktop.get_by_role("button", name="Notices", exact=True).click()
        expect(ui.items(desktop)).to_have_count(1)
        desktop.get_by_role("button", name="All", exact=True).click()
        # tapping a reply opens the conversation and counts as seen
        ui.items(desktop).filter(has_text="New in Release checklist").locator(".ac-open").click()
        expect(ui.turns(desktop)).to_have_count(6)
        expect(tab(desktop)).to_have_text("Updates (1)")
        desktop.get_by_test_id("ac-mark-all").click()
        expect(tab(desktop)).to_have_text("Updates")
        expect(tab(phone)).to_have_text("Updates")
        expect(desktop.locator(".ac-unseen")).to_have_count(0)
        tab(phone).tap()
        expect(ui.items(phone)).to_have_count(3)
        assert ui.small_targets(phone, ".ac") == []
        ui.no_sideways_scroll(phone)
        ui.shot(phone, "updates-phone-light")


def test_a_new_notice_shows_while_the_tab_is_open(server, desktop):
    ui.assistant(desktop, server.url)
    tab(desktop).click()
    expect(ui.items(desktop)).to_have_count(2)
    expect(tab(desktop)).to_have_text("Updates (2)")
    notice(server, "--title", "Spare cables arrived")
    expect(ui.items(desktop)).to_have_count(3)
    expect(tab(desktop)).to_have_text("Updates (3)")
    # the count on the rail (core redraws it when the route changes)
    desktop.goto(server.url.rstrip("/") + "/app/agents")
    rail = desktop.get_by_role("navigation", name="Pages").get_by_role("link", name="Assistant")
    expect(rail).to_have_attribute("aria-description", "3 waiting")


def test_a_failed_load_is_not_an_empty_feed(server, desktop):
    desktop.route("**/api/x/assistant-chat/feed?*", lambda route: route.abort())
    ui.assistant(desktop, server.url)
    tab(desktop).click()
    expect(desktop.get_by_test_id("ac-feed-error")).to_be_visible()
    expect(desktop.get_by_test_id("ac-none")).to_have_count(0)
    desktop.unroute("**/api/x/assistant-chat/feed?*")
    desktop.get_by_role("button", name="Retry").click()
    expect(ui.items(desktop)).to_have_count(2)
    desktop.watch.allow("ERR_FAILED|no unseen count")


def test_dark_updates(server):
    notice(server, "--title", "Build finished", "--tone", "error")
    with ui.opened(server.link(), ui.DESKTOP, "dark") as page:
        ui.assistant(page, server.url)
        tab(page).click()
        expect(ui.items(page)).to_have_count(3)
        ui.shot(page, "updates-dark")


def test_a_reply_reaches_the_other_device_by_itself(server, desktop):
    """What you wrote is never news. Once the reply is in, the list and the Updates of the other
    device show it, with nobody reloading anything."""
    ui.assistant(desktop, server.url, "/chat-1")
    with ui.opened(server.link(), ui.PHONE) as phone:
        ui.assistant(phone, server.url)
        row = ui.rows(phone).filter(has_text="Release checklist")
        expect(row).to_contain_text("6 turns")
        mine = "Who runs the nightly checks?"
        ui.box(desktop).fill(mine)
        ui.box(desktop).press("Control+Enter")
        expect(ui.turns(desktop).last).to_contain_text(f"echo: {mine}", timeout=15_000)
        expect(row).to_contain_text("8 turns", timeout=15_000)
        expect(row).to_contain_text(f"echo: {mine}")
        tab(phone).tap()
        news = ui.items(phone).filter(has_text="New in Release checklist")
        expect(news).to_have_count(1)
        expect(news).to_contain_text(f"echo: {mine}")
        expect(ui.items(phone).filter(has_text=mine).filter(has_not_text="echo:")).to_have_count(0)
