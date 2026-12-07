"""Render the hand-drawn report figures (docs/figures/src/fig_*.html) to PNG in docs/figures/.

    pip install playwright            # uses the installed Google Chrome, no browser download
    python src/scripts/render_figures.py

Each figure is an SVG drawn with rough.js; the page sets body[data-ready] once the fonts (Google Fonts, needs
internet) are loaded. The SVG is captured at twice its size so it stays sharp in the PDF.
"""

from pathlib import Path

from playwright.sync_api import sync_playwright

FIGURES = Path(__file__).resolve().parents[2] / "docs" / "figures"


def main() -> None:
    sources = sorted((FIGURES / "src").glob("fig_*.html"))
    with sync_playwright() as p:
        browser = p.chromium.launch(channel="chrome")
        page = browser.new_page(device_scale_factor=2)
        for src in sources:
            page.goto(src.as_uri())
            page.wait_for_selector("body[data-ready]", timeout=30_000)
            out = FIGURES / f"{src.stem}.png"
            page.locator("svg").screenshot(path=str(out))
            print(f"wrote {out.relative_to(FIGURES.parents[1])}")
        browser.close()


if __name__ == "__main__":
    main()
