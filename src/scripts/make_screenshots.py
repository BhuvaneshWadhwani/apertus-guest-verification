"""Take the frontend screenshots used in CatLovers_Report.tex (re-run whenever the UI changes).

    pip install playwright            # uses the installed Google Chrome, no browser download
    cd src
    python scripts/make_screenshots.py                    # real Apertus replies via the configured endpoint
    python scripts/make_screenshots.py --rules-only       # no model: fixed texts (for a quick layout check)

Starts the app on a temporary database (synthetic seed data; data/hotel.db is not touched), checks a guest into
room 101 at the front desk and issues a recovery card, then plays one guest conversation: an elderly guest without a
smartphone who uses the card. Writes PNGs to docs/figures/frontend/ (point \figdir in CatLovers_Report.tex there).
"""

import argparse
import os
import subprocess
import sys
import tempfile
import time
import urllib.request
from pathlib import Path

from playwright.sync_api import sync_playwright

ROOT = Path(__file__).resolve().parent.parent   # src/
REPO = ROOT.parent
GUEST_TEXT = "I'm 84 and I don't have a smartphone. The door won't open."
PIN = "4827"


def wait_for_server(url: str, timeout: float = 60) -> None:
    t0 = time.time()
    while time.time() - t0 < timeout:
        try:
            urllib.request.urlopen(url, timeout=2)
            return
        except Exception:
            time.sleep(0.5)
    raise RuntimeError("server did not start")


def main() -> None:
    p = argparse.ArgumentParser()
    p.add_argument("--rules-only", action="store_true")
    p.add_argument("--port", default="8010")
    a = p.parse_args()
    out = REPO / "docs" / "figures" / "frontend"
    out.mkdir(parents=True, exist_ok=True)
    base = f"http://localhost:{a.port}"
    env = os.environ | {"DB_PATH": str(Path(tempfile.mkdtemp()) / "shots.db"), "STAFF_TOKEN": "",
                        "ORIGIN": base, "APERTUS_BACKEND": "api",
                        "ROUTING_MODE": "rules_only" if a.rules_only else "apertus"}
    server = subprocess.Popen([sys.executable, "-m", "uvicorn", "app.main:app", "--port", a.port], cwd=ROOT, env=env)
    try:
        wait_for_server(base + "/api/status")
        with sync_playwright() as pw:
            browser = pw.chromium.launch(channel="chrome")
            page = browser.new_page(viewport={"width": 1280, "height": 820}, device_scale_factor=2)

            def shot(name: str) -> None:
                """Chat panel only if the UI has one (.app), else the whole page."""
                page.evaluate("document.querySelector('#log') && (document.querySelector('#log').scrollTop = 1e6)")
                page.wait_for_timeout(300)
                panel = page.locator(".lobby .app")
                (panel if panel.count() and panel.is_visible() else page).screenshot(path=str(out / name))

            # 1. front desk: check a guest into room 101, then issue a recovery card
            page.goto(base + "/checkin")
            page.locator(".room", has_text="101").click()
            page.click("#checkin")
            page.locator("#issue").wait_for()
            page.fill("#pin", PIN)
            page.click("#issue")
            page.wait_for_function("document.querySelector('#cardCode') && "
                                   "document.querySelector('#cardCode').textContent.trim().length >= 12")
            code = page.inner_text("#cardCode").strip()
            page.screenshot(path=str(out / "checkin_card.png"))

            # 2. guest at night: greeting with the quick choices, then the conversation
            page.goto(base + "/?kiosk=1")
            page.wait_for_timeout(800)
            page.screenshot(path=str(out / "landing.png"))
            page.fill("#text", GUEST_TEXT)
            page.press("#text", "Enter")
            card_button = page.locator("button", has_text="recovery card").first
            card_button.wait_for(timeout=90_000)
            page.wait_for_timeout(500)
            shot("conversation.png")

            # 3. card + PIN on the dedicated form (never in the chat), then the privacy receipt
            card_button.click()
            page.fill("input[name=code]", code)
            page.fill("input[name=pin]", PIN)
            shot("card_form.png")
            page.locator("form.card button", has_text="Confirm").click()
            page.locator(".receipt").wait_for(timeout=90_000)
            page.wait_for_timeout(500)
            shot("receipt.png")
            browser.close()
        print(f"screenshots written to {out.relative_to(REPO)}")
    finally:
        server.terminate()


if __name__ == "__main__":
    main()
