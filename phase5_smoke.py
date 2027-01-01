"""Read-only Playwright smoke test for the public, fictional NexaAttend preview."""

import argparse
import re
from urllib.parse import urlsplit

from playwright.sync_api import expect, sync_playwright

PUBLIC = "https://nexaattend-main.streamlit.app/"


def button(scope, name):
    return scope.get_by_role("button", name=name)


def preview(app):
    dialog = app.get_by_role("dialog")
    start = button(app, "Try the assistant")
    expect(start).to_be_visible(timeout=150_000)
    start.click()
    expect(dialog.get_by_text("Attendance assistant", exact=True)).to_be_visible()
    expect(dialog.get_by_text("7 / 10", exact=True)).to_be_visible()
    expect(dialog.get_by_text("70%", exact=True)).to_be_visible()
    expect(button(dialog, "Draft reminders")).to_have_count(0)
    dialog.get_by_role("textbox", name="Ask a question").fill(
        "How many classes do I need?"
    )
    button(dialog, re.compile("^Ask$")).click()
    expect(dialog.get_by_text("Attendance plan", exact=True)).to_be_visible()
    expect(dialog.get_by_text(re.compile("next 2 classes in a row"))).to_be_visible()
    print("Student preview passed for 7 of 10 at 75 percent")

    roles = dialog.get_by_role("radiogroup", name="Preview as")
    roles.get_by_text("Teacher", exact=True).click()
    button(dialog, "Draft reminders").click()
    expect(dialog.get_by_text("Reminder drafts", exact=True)).to_be_visible()
    expect(dialog.get_by_text("Nothing was sent.", exact=False)).to_be_visible()
    expect(dialog.locator("pre").filter(has_text="Hello ")).to_contain_text("7/10")
    expect(button(dialog, re.compile("^Send"))).to_have_count(0)
    print("Teacher preview produced a private draft without sending")
    roles.get_by_text("Student", exact=True).click()
    expect(button(dialog, "How many classes do I need?")).to_be_visible()
    expect(dialog.locator("pre").filter(has_text="Hello ")).to_have_count(0)
    button(dialog, "Close").click()
    expect(dialog).to_have_count(0)
    print("Switching roles hid the teacher draft")


def health(app):
    button(app, "How it works").click()
    button(app, "Check connection").click()
    for message in (
        "Student check-in and teacher review are connected.",
        "Attendance reports are connected.",
    ):
        expect(app.get_by_text(message, exact=True)).to_be_visible(timeout=30_000)
    print("Classroom and reporting connections passed")


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--local", help="Loopback Streamlit URL for preflight")
    local = parser.parse_args().local
    if local is not None:
        url = urlsplit(local)
        if url.scheme != "http" or url.hostname not in {"localhost", "127.0.0.1"}:
            parser.error("--local requires a loopback HTTP URL")
    expect.set_options(timeout=20_000)
    with sync_playwright() as engine:
        browser = engine.chromium.launch()
        try:
            page = browser.new_page(viewport={"width": 390, "height": 844}, permissions=[])
            page.goto(local or PUBLIC, wait_until="domcontentloaded", timeout=60_000)
            app = page if local else page.frame_locator('iframe[title="streamlitApp"]')
            preview(app)
            expect(button(app, "Attendance calculator")).to_be_visible()
            if not local:
                health(app)
        finally:
            browser.close()


if __name__ == "__main__":
    main()
