"""Export technical_report.md to CatLovers_Report.pdf (A4) with the installed Google Chrome.

    pip install markdown playwright pymupdf     # report tooling only, not needed to run the app
    python src/scripts/render_figures.py        # only when a figure in docs/figures/src/ changed
    python src/scripts/export_report_pdf.py

Markdown becomes styled print HTML, local images are embedded, Chrome prints it, and the page count is checked.
Layout adapted from the Alpine Descent team's report exporter (github.com/KTFish/alpine-descent, Apache-2.0).
"""

import argparse
import base64
import mimetypes
import re
from pathlib import Path

import markdown
from playwright.sync_api import sync_playwright

REPO = Path(__file__).resolve().parents[2]

CSS = """
@page { size: A4; margin: 12mm 13mm 14mm 13mm; }
* { box-sizing: border-box; }
body { font-family: "Segoe UI", -apple-system, Helvetica, Arial, sans-serif; font-size: 8.6pt; line-height: 1.34;
       color: #1a1a1a; margin: 0; }
h1 { font-size: 14.5pt; line-height: 1.2; margin: 0 0 5pt; border-bottom: 1.5pt solid #222; padding-bottom: 3pt; }
h2 { font-size: 10.5pt; margin: 9pt 0 4pt; color: #111; border-bottom: 0.5pt solid #ccc; padding-bottom: 1.5pt;
     break-after: avoid; }
h3 { font-size: 9.2pt; margin: 7pt 0 3pt; break-after: avoid; }
p { margin: 0 0 4.5pt; }
ul, ol { margin: 0 0 4.5pt; padding-left: 15pt; }
li { margin-bottom: 2pt; }
code { font-family: Consolas, ui-monospace, monospace; font-size: 7.8pt; background: #f4f4f6; padding: 0.5pt 2.5pt;
       border-radius: 2pt; }
pre { background: #f4f4f6; border: 0.5pt solid #ddd; border-radius: 3pt; padding: 4.5pt 7pt; margin: 4pt 0 5.5pt;
      font-size: 7.6pt; line-height: 1.3; white-space: pre-wrap; break-inside: avoid; }
pre code { background: none; padding: 0; }
table { width: 100%; border-collapse: collapse; margin: 4.5pt 0 6pt; font-size: 7.8pt; line-height: 1.26; }
th, td { border: 0.5pt solid #ccc; padding: 3pt 4.5pt; text-align: left; vertical-align: top; }
th { background: #f0f2f5; font-weight: 600; }
tr { break-inside: avoid; }
img { display: block; max-width: 100%; max-height: 82mm; width: auto; height: auto; margin: 4pt auto 6pt;
      break-inside: avoid; }
td img { max-height: 52mm; }
a { color: #1a56db; text-decoration: none; }
"""

FOOTER = ('<div style="width:100%; font-size:7.5pt; color:#666; padding-right:13mm; text-align:right; '
          'font-family:Segoe UI, Helvetica, Arial, sans-serif;">'
          '<span class="pageNumber"></span> / <span class="totalPages"></span></div>')


def inline_images(html: str, base_dir: Path) -> str:
    """Embed local image references as base64 data URIs, so the HTML is self-contained."""
    def repl(match: re.Match) -> str:
        path = (base_dir / match.group(1)).resolve()
        if not path.is_file():
            return match.group(0)
        mime = mimetypes.guess_type(path.name)[0] or "image/png"
        return f'src="data:{mime};base64,{base64.b64encode(path.read_bytes()).decode("ascii")}"'
    return re.sub(r'src="(?!data:|https?:)([^"]+)"', repl, html)


def build_html(md_path: Path) -> str:
    body = markdown.markdown(md_path.read_text(encoding="utf-8"),
                             extensions=["tables", "fenced_code", "sane_lists", "toc"])
    body = inline_images(body, md_path.parent)
    return (f'<!doctype html><html lang="en"><head><meta charset="utf-8"><title>CatLovers technical report</title>'
            f'<style>{CSS}</style></head><body>{body}</body></html>')


def main() -> None:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--input", type=Path, default=REPO / "technical_report.md")
    p.add_argument("--output", type=Path, default=REPO / "CatLovers_Report.pdf")
    p.add_argument("--max-pages", type=int, default=6, help="warn above this many pages (0: no check)")
    args = p.parse_args()

    html = build_html(args.input.resolve())
    with sync_playwright() as pw:
        browser = pw.chromium.launch(channel="chrome")
        page = browser.new_page()
        page.set_content(html, wait_until="load")
        page.pdf(path=str(args.output), format="A4", print_background=True, prefer_css_page_size=True,
                 display_header_footer=True, header_template="<div></div>", footer_template=FOOTER)
        browser.close()

    import pymupdf
    with pymupdf.open(args.output) as doc:
        pages = len(doc)
    print(f"wrote {args.output.name} ({pages} pages)")
    if args.max_pages and pages > args.max_pages:
        print(f"warning: more than {args.max_pages} pages")


if __name__ == "__main__":
    main()
