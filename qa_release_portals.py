"""Non-writing release checks on the public Streamlit portals. No sign-in attempts."""
import re
from playwright.sync_api import expect, sync_playwright

URL = "https://nexaattend-main.streamlit.app/"


def check(browser, mobile):
    width, height = (390, 844) if mobile else (1440, 900)
    context = browser.new_context(
        viewport={"width": width, "height": height},
        is_mobile=mobile, has_touch=mobile, permissions=[],
    )
    try:
        page = context.new_page()
        page.goto(URL, wait_until="domcontentloaded", timeout=60_000)
        app = page.frame_locator('iframe[title="streamlitApp"]')
        def button(label):
            return app.get_by_role("button", name=label)
        def number(label, value):
            box = app.get_by_role("spinbutton", name=label, exact=True)
            box.fill(str(value))
            box.press("Enter")
            expect(box).to_have_value(str(value))
        def clean():
            expect(app.get_by_test_id("stException")).to_have_count(0)

        expect(button("Preview live scan")).to_be_visible(timeout=120_000)
        button("Attendance calculator").click()
        expect(app.get_by_text("No classes yet.", exact=False)).to_be_visible()
        number("Classes held", 40)
        expect(app.get_by_text("0 / 40", exact=True)).to_be_visible()
        number("Classes attended", 28)
        expect(app.get_by_text("8 classes", exact=True)).to_be_visible()
        expect(app.get_by_text("36 of 48", exact=False)).to_be_visible()
        number("Classes attended", 41)
        expect(app.get_by_text("exceed classes held", exact=False)).to_be_visible()
        number("Classes attended", 36)
        expect(app.get_by_text("You meet your target.", exact=False)).to_be_visible()
        number("Target (%)", 100)
        expect(app.get_by_text("can approach 100%", exact=False)).to_be_visible()
        clean()
        app.get_by_role("dialog").get_by_role("button", name="Close").click()
        expect(app.get_by_role("dialog")).to_have_count(0)
        print(f"{width}px: live calculator verified for empty, recovery, impossible, invalid and met targets", flush=True)

        button("Continue as student").click()
        expect(app.get_by_text("Student portal", exact=True)).to_be_visible()
        expect(button("Restart camera")).to_have_count(0)
        app.get_by_text("Sign in", exact=True).click()
        expect(app.get_by_text("Take one photo of just yourself to sign in.", exact=True)).to_be_visible()
        expect(button("Restart camera")).to_have_count(1)
        app.get_by_text("Sign up", exact=True).click()
        expect(app.get_by_text(re.compile("Photo 1 of 3"))).to_be_visible()
        expect(app.get_by_text("For the next two", exact=False)).to_be_visible()
        expect(app.get_by_role("textbox", name="Full name")).to_be_visible()
        expect(app.get_by_text("Take one photo of just yourself to sign in.", exact=True)).to_have_count(0)
        clean()
        button("Back").click()
        expect(button("Continue as teacher")).to_be_visible()
        print(f"{width}px: student choice, one-photo sign-in and separate three-view registration passed", flush=True)

        button("Continue as teacher").click()
        expect(app.get_by_placeholder("Enter your username")).to_be_visible()
        expect(app.get_by_placeholder("Enter your password")).to_have_attribute("type", "password")
        button("Create a teacher account").click()
        expect(app.get_by_placeholder("Repeat your password")).to_have_attribute("type", "password")
        expect(app.get_by_role("textbox", name="Full name")).to_be_visible()
        button("Already have an account? Sign in").click()
        expect(app.get_by_placeholder("Enter your username")).to_be_visible()
        clean()
        button("Back").click()
        expect(button("Preview live scan")).to_be_visible()
        clean()
        print(f"{width}px: teacher sign-in, registration and return to homepage passed", flush=True)
    finally:
        context.close()


with sync_playwright() as engine:
    expect.set_options(timeout=18_000)
    browser = engine.chromium.launch()
    try:
        for mobile in [False, True]:
            check(browser, mobile)
    finally:
        browser.close()
