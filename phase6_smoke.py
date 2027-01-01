"""Verify the camera-free public demo or an isolated, local fake-device scan."""

import argparse
from urllib.parse import urlsplit

from playwright.sync_api import expect, sync_playwright

PUBLIC = "https://nexaattend-main.streamlit.app/"


def button(scope, name):
    return scope.get_by_role("button", name=name)


def complete(page, dialog, suggested, unresolved):
    # The camera's browser-side status alone does not establish server completion.
    expect(dialog.get_by_role("heading", name="Scan complete")).to_be_visible(
        timeout=60_000
    )
    expect(dialog.get_by_text("6 of 6 frames checked", exact=True)).to_be_visible()
    for label, count in (("Suggested", suggested), ("Needs review", unresolved)):
        card = dialog.locator(".report-metrics > div").filter(
            has=page.get_by_text(label, exact=True)
        )
        expect(card.locator("b")).to_have_text(str(count))


def public_demo(page, app):
    launch = button(app, "Preview live scan")
    expect(launch).to_be_visible(timeout=150_000)
    launch.click()
    dialog = app.get_by_role("dialog")
    expect(button(dialog, "Show all six frames")).to_be_visible()
    expect(button(dialog, "Start camera")).to_have_count(0)
    expect(dialog.locator("video")).to_have_count(0)
    button(dialog, "Show all six frames").click()
    complete(page, dialog, 20, 4)
    expect(dialog.get_by_role("heading", name="Class attendance outlook")).to_be_visible()
    expect(button(dialog, "Start camera")).to_have_count(0)
    expect(button(dialog, "Save attendance")).to_have_count(0)
    expect(dialog.locator("video")).to_have_count(0)
    expect(app.get_by_test_id("stException")).to_have_count(0)
    button(dialog, "Close").click()
    expect(dialog).to_have_count(0)
    print("Public six-frame preview and class outlook passed without camera controls")


def open_camera(page, dialog):
    # Playwright's locators pierce the open Streamlit v2 shadow root.
    button(page, "Live video").click()
    expect(button(dialog, "Review roster")).to_be_disabled()
    button(dialog, "Start camera").click()
    begin = button(dialog, "Begin scan")
    expect(begin).to_be_visible()
    expect(begin).to_be_enabled()
    video = dialog.locator("video")
    expect(video).to_be_visible()
    track = video.evaluate_handle("v => v.srcObject.getVideoTracks()[0]")
    assert track.evaluate("t => t.readyState") == "live"
    return track


def check_stopped(page, track):
    # Hold the actual fake track across component unmount. Hiding the video alone
    # would leave it running and must fail this check.
    try:
        page.wait_for_function(
            "t => t.readyState === 'ended'", arg=track, timeout=10_000
        )
    finally:
        track.dispose()


def local_scan(page):
    expect(button(page, "Live video")).to_be_visible(timeout=90_000)
    dialog = page.get_by_role("dialog")
    track = open_camera(page, dialog)
    button(dialog, "Close").click()
    expect(dialog).to_have_count(0)
    check_stopped(page, track)
    print("Closing the dialog stopped the simulated camera", flush=True)

    track = open_camera(page, dialog)
    button(dialog, "Begin scan").click()
    complete(page, dialog, 1, 1)
    check_stopped(page, track)
    print("Six-frame scan stopped with one suggestion and one unresolved row", flush=True)

    button(dialog, "Review roster").click()
    save = button(dialog, "Save attendance")
    expect(save).to_be_visible()
    expect(save).to_be_disabled()
    expect(dialog.get_by_text("1 present", exact=False)).to_be_visible()
    expect(dialog.get_by_text("1 to review", exact=False)).to_be_visible()
    button(dialog, "Discard scan").click()
    expect(dialog).to_have_count(0)
    expect(button(page, "Live video")).to_be_enabled()
    expect(page.get_by_test_id("stException")).to_have_count(0)
    print("Review blocked an unresolved save and discarded the simulated scan")


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--local", help="Loopback URL of the isolated CI fixture")
    parser.add_argument("--public", action="store_true", help="Exercise the camera-free demo")
    args = parser.parse_args()
    if args.local:
        url = urlsplit(args.local)
        if url.scheme != "http" or url.hostname not in {"localhost", "127.0.0.1"}:
            parser.error("--local requires a loopback HTTP URL")
    camera_test = bool(args.local) and not args.public
    flags = [
        "--use-fake-device-for-media-stream", "--use-fake-ui-for-media-stream"
    ] if camera_test else []
    expect.set_options(timeout=20_000)
    with sync_playwright() as engine:
        browser = engine.chromium.launch(args=flags)
        try:
            page = browser.new_page(
                viewport={"width": 1366, "height": 900} if camera_test
                else {"width": 390, "height": 844},
                permissions=[],
            )
            if camera_test:
                # Override Playwright's empty permission list on loopback only.
                # Chromium is running with its artificial video device.
                page.context.grant_permissions(["camera"], origin=args.local)
            page.goto(args.local or PUBLIC, wait_until="domcontentloaded", timeout=60_000)
            if camera_test:
                assert urlsplit(page.url).hostname == url.hostname
                local_scan(page)
            else:
                app = page if args.local else page.frame_locator('iframe[title="streamlitApp"]')
                public_demo(page, app)
        finally:
            browser.close()


if __name__ == "__main__":
    main()
