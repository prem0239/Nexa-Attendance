"""Read-only Playwright smoke test for the public, fictional NexaAttend preview."""

import argparse
import csv
import io
import re
from urllib.parse import urlsplit

from playwright.sync_api import expect, sync_playwright

PUBLIC = "https://nexaattend-main.streamlit.app/"


def button(scope, name):
    return scope.get_by_role("button", name=name)


def ask(dialog, question, title):
    dialog.get_by_role("textbox", name="Ask a question").fill(question)
    dialog.get_by_role("button", name="Ask", exact=True).click()
    expect(dialog.get_by_text(title, exact=True)).to_be_visible()


def check_answer_csv(payload, *, teacher):
    reader = csv.DictReader(io.StringIO(payload.decode("utf-8-sig"), newline=""), strict=True)
    rows = list(reader)
    assert len(rows) == 1, "Only one fictional result should be exported"
    row = rows[0]
    expected = {
        "Subject": "Database Systems", "Classes": "10", "Attended": "7",
        "Absent": "3", "Late": "1", "Rate": "70%",
        "Target": "75%" if teacher else "80%", "Needed": "2" if teacher else "5",
    }
    for field, value in expected.items():
        assert row.get(field) == value, f"Unexpected CSV value for {field}"
    assert "Now" not in row, "The previous projection leaked into the answer"
    assert "Arun" not in str(row), "A student above target leaked into the export"
    if teacher:
        assert row["Student"].startswith("Mira"), "Wrong reminder recipient"
    else:
        assert "Student" not in row and "Mira" not in str(row), "Student export contains names"


def download_answer(page, dialog, *, teacher):
    with page.expect_download(timeout=30_000) as pending:
        button(dialog, "Download answer").click()
    download = pending.value
    try:
        assert download.suggested_filename == "nexa-attendance-answer.csv"
        check_answer_csv(download.path().read_bytes(), teacher=teacher)
    finally:
        download.delete()


def expect_no_result(dialog):
    expect(button(dialog, "Download answer")).to_have_count(0)
    expect(dialog.locator("pre").filter(has_text="Hello ")).to_have_count(0)
    expect(dialog.get_by_test_id("stDataFrame")).to_have_count(0)


def preview(page, app):
    dialog = app.get_by_role("dialog")
    start = button(app, "Try the assistant")
    expect(start).to_be_visible(timeout=150_000)
    start.click()
    expect(dialog.get_by_text("Attendance assistant", exact=True)).to_be_visible()
    expect(dialog.get_by_text("7 / 10", exact=True)).to_be_visible()
    expect(dialog.get_by_text("70%", exact=True)).to_be_visible()
    expect(button(dialog, "Draft reminders")).to_have_count(0)
    button(dialog, re.compile(r"Next.*attend 2 classes")).click()
    expect(dialog.get_by_text("9/12 attended (75%)")).to_be_visible()
    expect(dialog.get_by_text("7 / 10", exact=True)).to_be_visible()
    ask(dialog, "How many classes do I need to reach 80%?", "Attendance plan")
    expect(dialog.get_by_text("next 5 classes in a row")).to_be_visible()
    download_answer(page, dialog, teacher=False)
    ask(dialog, "How many classes do I need?", "Attendance plan")
    expect(dialog.get_by_text(re.compile("next 2 classes in a row"))).to_be_visible()
    print("Projection, typed 80% target, original 75% target and student CSV passed")
    for question, title in (
        ("Draft reminders", "Teacher tool"),
        ("Mark me present", "Read-only assistant"),
        ("What is the weather?", "Try another question"),
    ):
        ask(dialog, question, title)
        expect_no_result(dialog)
    print("Student preview refused restricted, write and unsupported requests")

    roles = dialog.get_by_role("radiogroup", name="Preview as")
    roles.get_by_text("Teacher", exact=True).click()
    expect(dialog.get_by_text("16 / 20", exact=True)).to_be_visible()
    ask(dialog, "Send reminders", "Read-only assistant")
    expect_no_result(dialog)
    dialog.get_by_role("button", name="Draft reminders", exact=True).click()
    expect(dialog.get_by_text("Reminder drafts", exact=True)).to_be_visible()
    expect(dialog.get_by_text("Nothing was sent.", exact=False)).to_be_visible()
    expect(dialog.locator("pre").filter(has_text="Hello ")).to_contain_text("7/10")
    expect(button(dialog, re.compile(r"\bSend\b", re.I))).to_have_count(0)
    download_answer(page, dialog, teacher=True)
    print("Teacher draft and below-target CSV passed")
    roles.get_by_text("Student", exact=True).click()
    expect(button(dialog, "How many classes do I need?")).to_be_visible()
    expect(dialog.get_by_text("7 / 10", exact=True)).to_be_visible()
    expect(button(dialog, "Draft reminders")).to_have_count(0)
    expect(dialog.locator("pre").filter(has_text="Hello ")).to_have_count(0)
    expect(dialog.get_by_text("Reminder drafts", exact=True)).to_have_count(0)
    expect(app.get_by_test_id("stException")).to_have_count(0)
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
            for width, height, mobile in ((1440, 900, False), (390, 844, True)):
                print(f"Testing {width}x{height} in a fresh browser context", flush=True)
                context = browser.new_context(
                    viewport={"width": width, "height": height},
                    is_mobile=mobile, has_touch=mobile, permissions=[], accept_downloads=True,
                )
                try:
                    page = context.new_page()
                    page.goto(local or PUBLIC, wait_until="domcontentloaded", timeout=60_000)
                    app = page if local else page.frame_locator('iframe[title="streamlitApp"]')
                    preview(page, app)
                    expect(button(app, "Attendance calculator")).to_be_visible()
                    if not local:
                        health(app)
                finally:
                    context.close()
        finally:
            browser.close()


if __name__ == "__main__":
    main()
