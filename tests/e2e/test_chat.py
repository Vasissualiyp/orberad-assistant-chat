"""Conversations in the browser."""

from __future__ import annotations

import pytest
import ui
from playwright.sync_api import expect


def open_first(page, server):
    ui.assistant(page, server.url)
    ui.rows(page).filter(has_text="Release checklist").locator(".ac-open").click()
    expect(ui.turns(page)).to_have_count(6)


def test_list_and_open(server, desktop):
    desktop.goto(server.url)
    expect(desktop.locator(".list .card").first).to_be_visible()
    desktop.keyboard.press("g")
    desktop.keyboard.press("e")
    expect(ui.rows(desktop)).to_have_count(3)
    desktop.get_by_test_id("ac-archived").click()
    expect(ui.rows(desktop)).to_have_count(4)
    desktop.get_by_test_id("ac-archived").click()
    expect(ui.rows(desktop)).to_have_count(3)
    # the keys: j and Enter open the next one
    desktop.locator("h1", has_text="Assistant").click()
    desktop.keyboard.press("j")
    desktop.keyboard.press("Enter")
    expect(desktop.locator(".ac-heading h2")).to_have_text("Release checklist")
    expect(ui.turns(desktop)).to_have_count(6)
    expect(desktop.get_by_test_id("ac-conv")).to_contain_text("calendar.lookup ok")
    expect(desktop.locator(".ac-body strong").first).to_have_text("Thursday at 18:30")
    chips = desktop.locator(".ac-head").get_by_test_id("ac-agent")
    expect(chips).to_have_count(2)
    ui.no_sideways_scroll(desktop)
    ui.shot(desktop, "page-light")
    desktop.keyboard.press("i")
    expect(ui.box(desktop)).to_be_focused()
    desktop.keyboard.press("Escape")
    expect(ui.box(desktop)).not_to_be_focused()
    chips.filter(has_text="build-docs").click()
    expect(desktop).to_have_url(__import__("re").compile("/app/agents/"))


def test_send_and_reply(server, desktop):
    open_first(desktop, server)
    server.mode("ask", "slow:1")
    ui.box(desktop).fill("which hymn first?")
    ui.box(desktop).press("Control+Enter")
    expect(desktop.locator(".ac-pending")).to_contain_text("sending...")
    expect(ui.box(desktop)).to_have_value("")
    ui.shot(desktop, "sending-light")
    expect(ui.turns(desktop).last).to_contain_text("echo: which hymn first?", timeout=8000)
    expect(desktop.locator(".ac-pending")).to_have_count(0)
    expect(ui.turns(desktop)).to_have_count(8)


def test_a_failed_send_gives_the_text_back(server, desktop):
    open_first(desktop, server)
    server.mode("ask", "fail:upstream")
    ui.box(desktop).fill("keep me")
    desktop.get_by_test_id("ac-send").click()
    ui.toast(desktop, "Not sent. Your assistant cannot be reached right now.")
    expect(ui.box(desktop)).to_have_value("keep me")
    expect(ui.turns(desktop)).to_have_count(6)
    ui.box(desktop).fill("x" * 20_001)
    assert len(ui.box(desktop).input_value()) == 20_001
    desktop.get_by_test_id("ac-send").click()
    ui.toast(desktop, "A message is limited to 20000 characters.")
    assert len(server.calls("ask")) == 1
    desktop.watch.allow("503")


def test_drafts_and_no_old_content_under_a_new_title(server, desktop):
    open_first(desktop, server)
    ui.box(desktop).fill("one more idea")
    server.mode("conv.show", "slow:2")
    ui.rows(desktop).filter(has_text="Notes on the backup").locator(".ac-open").click()
    expect(desktop.locator(".ac-heading h2")).to_have_text("Loading…")
    expect(ui.turns(desktop)).to_have_count(0)
    expect(desktop.get_by_test_id("ac-closed")).to_have_text(
        "This conversation is read-only here.", timeout=8000
    )
    expect(ui.box(desktop)).to_be_hidden()
    ui.shot(desktop, "readonly-light")
    server.mode("conv.show", "ok")
    ui.rows(desktop).filter(has_text="Release checklist").locator(".ac-open").click()
    expect(ui.box(desktop)).to_have_value("one more idea")


def test_hostile_text(server, desktop):
    requested = []
    desktop.on("request", lambda r: requested.append(r.url))
    ui.assistant(desktop, server.url, "/chat-3")
    expect(ui.turns(desktop)).to_have_count(2)
    reply = ui.turns(desktop).last
    expect(reply.locator("strong")).to_have_text("bold")
    assert desktop.locator(".ac-turns img, .ac-turns script, .ac-turns iframe").count() == 0
    hrefs = [a.get_attribute("href") for a in reply.locator("a").all()]
    assert hrefs == ["https://example.com/x.png"]
    assert desktop.evaluate("window.__pwned") is None
    assert not [u for u in requested if "example.com" in u]
    assert (
        desktop.locator(".ac-turns [onerror], .ac-turns [onclick], .ac-turns [style]").count() == 0
    )
    ui.no_sideways_scroll(desktop)
    ui.shot(desktop, "hostile-light")
    # your own words are text, never markup
    mine = "<b>mine</b> <img src=x onerror=window.__pwned=1> **not bold**"
    ui.box(desktop).fill(mine)
    ui.box(desktop).press("Control+Enter")
    yours = desktop.locator(".ac-turn.ac-mine").filter(has_text="<b>mine</b>")
    sent = yours.first
    expect(sent.locator(".ac-body")).to_have_text(mine)
    expect(ui.turns(desktop).last).to_contain_text("echo:", timeout=8000)
    expect(yours).to_have_count(1)
    expect(yours.locator("b, img, strong")).to_have_count(0)
    assert desktop.evaluate("window.__pwned") is None


def test_new_conversation(server, desktop):
    ui.assistant(desktop, server.url)
    desktop.get_by_test_id("ac-new").click()
    box = desktop.get_by_test_id("ac-sheet-input")
    expect(box).to_be_focused()
    expect(box).to_have_attribute("placeholder", "What should your assistant do or answer?")
    box.fill("plan the week")
    ui.shot(desktop, "new-sheet-light")
    desktop.get_by_test_id("ac-sheet-send").click()
    expect(ui.sheet(desktop)).to_have_count(0)
    expect(ui.turns(desktop).last).to_contain_text("echo: plan the week", timeout=8000)
    expect(ui.rows(desktop).filter(has_text="plan the week")).to_have_count(1)


def test_discuss_an_agent(server, desktop):
    desktop.goto(server.url)
    card = desktop.locator(".list .card").filter(has_text="build-docs").first
    card.click(button="right")
    desktop.get_by_role("menuitem", name="Discuss with your assistant").click()
    expect(ui.sheet(desktop)).to_contain_text("Ask your assistant about build-docs")
    expect(ui.sheet(desktop)).to_contain_text("without secrets")
    box = desktop.get_by_test_id("ac-sheet-input")
    expect(box).to_have_attribute("placeholder", "Your question about this agent")
    ui.shot(desktop, "discuss-light")
    desktop.get_by_test_id("ac-sheet-input").fill("how far is it?")
    desktop.get_by_test_id("ac-sheet-input").press("Control+Enter")
    expect(ui.turns(desktop).last).to_contain_text("echo: how far is it?", timeout=8000)
    [ask] = server.calls("ask")
    [item] = ask["context"]
    assert item["kind"] == "agent" and "build-docs" in item["text"]


def test_an_assistant_that_cannot_list(server, desktop):
    server.mode("conv.list", "unsupported")
    server.mode("conv.show", "unsupported")
    ui.assistant(desktop, server.url)
    expect(desktop.get_by_test_id("ac-nolist")).to_have_text(
        "Your assistant does not list its conversations."
    )
    desktop.get_by_test_id("ac-new").click()
    desktop.get_by_test_id("ac-sheet-input").fill("hello")
    desktop.get_by_test_id("ac-sheet-send").click()
    ui.toast(desktop, "Sent. Your assistant does not show conversations here.")


def test_unreachable_is_not_empty(server):
    server.mode("conv.list", "fail:upstream")  # before any device has asked for the list
    with ui.opened(server.link(), ui.DESKTOP) as page:
        page.watch.allow("503|no unseen count")
        ui.assistant(page, server.url)
        expect(page.get_by_test_id("ac-list-error")).to_contain_text("cannot be reached")
        expect(page.get_by_test_id("ac-none")).to_have_count(0)
        ui.shot(page, "unreachable-light")
        server.mode("conv.list", "ok")
        page.get_by_role("button", name="Retry").click()
        expect(ui.rows(page)).to_have_count(3)
        # an answer from before is shown, and says that it is old
        server.mode("conv.list", "fail:upstream")
        page.keyboard.press("r")
        expect(page.get_by_test_id("ac-stale")).to_contain_text("out of date since")
        expect(ui.rows(page)).to_have_count(3)


@pytest.mark.parametrize("server", ["bare"], indirect=True)
def test_no_bridge(server, desktop):
    ui.assistant(desktop, server.url)
    expect(desktop.get_by_test_id("ac-nosource")).to_have_text(
        "Connect an assistant to chat with it."
    )
    expect(desktop.get_by_test_id("ac-new")).to_have_count(0)
    ui.shot(desktop, "nosource-light")
    desktop.get_by_test_id("ac-tab-updates").click()
    expect(desktop.get_by_test_id("ac-none")).to_have_text("Nothing new in the last day.")


def test_a_viewer_gets_nothing(server):
    with ui.opened(server.link(viewer=True), ui.DESKTOP) as page:
        page.goto(server.url.rstrip("/") + "/app/x/assistant")
        expect(page.get_by_text("This device can only look")).to_be_visible()
        expect(page.get_by_test_id("ac-page")).to_have_count(0)
        rail = page.get_by_role("navigation", name="Pages")
        expect(rail.get_by_role("link", name="Agents")).to_be_visible()
        expect(rail.get_by_role("link", name="Assistant")).to_have_count(0)


def test_phone_and_dark(server, phone):
    ui.assistant(phone, server.url)
    expect(ui.rows(phone)).to_have_count(3)
    assert ui.small_targets(phone, ".ac") == []
    ui.no_sideways_scroll(phone)
    ui.shot(phone, "list-phone-light")
    ui.rows(phone).filter(has_text="Release checklist").locator(".ac-open").tap()
    expect(ui.turns(phone)).to_have_count(6)
    expect(ui.rows(phone).first).to_be_hidden()
    expect(phone.get_by_test_id("ac-back")).to_be_visible()
    expect(ui.box(phone)).to_be_in_viewport(ratio=1)
    expect(phone.get_by_test_id("ac-send")).to_be_in_viewport(ratio=1)
    assert ui.small_targets(phone, ".ac") == []
    ui.no_sideways_scroll(phone)
    ui.shot(phone, "chat-phone-light")
    phone.get_by_test_id("ac-back").tap()
    expect(ui.rows(phone).first).to_be_visible()
    phone.get_by_test_id("ac-new").tap()
    assert ui.small_targets(phone, "dialog.sheet") == []
    ui.shot(phone, "new-sheet-phone-light")
    with ui.opened(server.link(), ui.PHONE, "dark") as dark:
        ui.assistant(dark, server.url, "/chat-1")
        expect(ui.turns(dark)).to_have_count(6)
        ui.shot(dark, "chat-phone-dark")
    with ui.opened(server.link(), ui.DESKTOP, "dark") as wide:
        ui.assistant(wide, server.url, "/chat-1")
        expect(ui.turns(wide)).to_have_count(6)
        ui.shot(wide, "page-dark")


def test_older_messages(server, desktop):
    """A long conversation shows its newest page; "Older..." adds the rest above without moving
    what is on the screen."""
    ui.assistant(desktop, server.url, "/chat-4")
    expect(ui.turns(desktop)).to_have_count(40)
    older = desktop.get_by_test_id("ac-older")
    expect(older).to_be_visible()
    expect(ui.turns(desktop).first).to_contain_text("Packet 5: who takes it?")
    desktop.locator(".ac-turns").evaluate("(el) => { el.scrollTop = 0; }")
    seen = ui.turns(desktop).first
    top = seen.bounding_box()["y"]
    older.click()
    expect(ui.turns(desktop)).to_have_count(50)
    expect(older).to_have_count(0)
    expect(ui.turns(desktop).first).to_contain_text("Who has adapters?")
    kept = desktop.locator('.ac-turn[data-id="s-11"]')
    expect(kept).to_be_in_viewport()
    assert abs(kept.bounding_box()["y"] - top) < 2
    ui.shot(desktop, "older-light")
