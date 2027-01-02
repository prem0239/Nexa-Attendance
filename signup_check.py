"""Test three-photo signup on loopback with fake media and no database access."""
import io
import re
from PIL import Image
from playwright.sync_api import sync_playwright, expect

URL = 'http://127.0.0.1:8503'

def check(browser, mobile, fallback):
    context = browser.new_context(is_mobile=mobile, has_touch=mobile,
        viewport={"width": 390 if mobile else 1280, "height": 844 if mobile else 900})
    context.grant_permissions(["camera"], origin=URL)
    page = context.new_page()
    try:
        page.goto(URL)
        def button(name):
            return page.get_by_role("button", name=name)
        button("Continue as student").click()
        page.get_by_text("Sign up", exact=True).click()
        name = page.get_by_role("textbox",name="Full name")
        name.fill("Camera Test")
        name.press("Enter")
        for step in (1,2,3):
            expect(page.get_by_text(re.compile(f"Photo {step} of 3"))).to_be_visible()
            expect(button("Create account")).to_have_count(0)
            if fallback and step >= 2:
                if step == 2:
                    page.get_by_text("Upload photo", exact=True).click()
                data = io.BytesIO()
                Image.new("RGB", (300, 300), (40 * step, 0, 0)).save(data, format="JPEG")
                upload = page.locator('input[type=file]')
                expect(upload).to_have_count(1)
                upload.set_input_files({"name": f"sample-{step}.jpg", "mimeType":"image/jpeg", "buffer":data.getvalue()})
            else:
                capture = button(re.compile("^Take Photo$", re.I))
                expect(capture).to_be_enabled()
                camera = page.get_by_test_id("stCameraInput").locator("video")
                expect(camera).to_be_visible()
                page.wait_for_function("() => Array.from(document.querySelectorAll('video')).some(v => v.readyState >= 2 && v.videoWidth > 0)")
                capture.click()
        expect(page.get_by_text("All 3 photos accepted", exact=True)).to_be_visible()
        expect(page.get_by_test_id("stCameraInput")).to_have_count(0)
        expect(page.get_by_test_id("stException")).to_have_count(0)
        button("Create account").click()
        expect(page.get_by_role("heading",name="My subjects")).to_be_visible()
        expect(page.get_by_test_id("stException")).to_have_count(0)
        print(f"3 photos, confirmation and simulated signup passed: mobile={mobile}, uploads={fallback}", flush=True)
    except Exception:
        print(page.locator("body").inner_text()[:750])
        raise
    finally:
        context.close()

with sync_playwright() as engine:
    expect.set_options(timeout=18_000)
    browser = engine.chromium.launch(args=["--use-fake-device-for-media-stream","--use-fake-ui-for-media-stream"])
    try:
        check(browser, True, False)
        check(browser, True, True)
        check(browser, False, False)
    finally:
        browser.close()
