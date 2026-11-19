"""Export docs/TEAM_HANDOFF.md to docs/TEAM_HANDOFF.pdf (figures and tables rendered).

    python -m scripts.export_handoff_pdf

Markdown → HTML (python-markdown, with print CSS) → PDF via headless Google Chrome / Chromium.
Image paths in the Markdown are relative to docs/, so the HTML gets a <base> pointing there.
"""

import argparse
import shutil
import subprocess
import tempfile
from pathlib import Path

import markdown

SOURCE = Path("docs/TEAM_HANDOFF.md")
OUTPUT = Path("docs/TEAM_HANDOFF.pdf")
CHROME_CANDIDATES = [
    "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
    "/Applications/Chromium.app/Contents/MacOS/Chromium",
    "google-chrome", "chromium", "chromium-browser",
]

CSS = """
@page { size: Letter; margin: 15mm 14mm 16mm 14mm; }
body { font-family: -apple-system, "Helvetica Neue", Arial, sans-serif; font-size: 10pt; line-height: 1.42;
       color: #1b1b1b; }
h1 { font-size: 19pt; margin: 0 0 6pt; }
h2 { font-size: 14pt; margin: 18pt 0 6pt; padding-bottom: 3pt; border-bottom: 1.5px solid #d9d8d3;
     break-after: avoid; }
h3 { font-size: 11.5pt; margin: 12pt 0 4pt; break-after: avoid; }
p, li { orphans: 3; widows: 3; }
code { font-family: Menlo, Consolas, monospace; font-size: 8.4pt; background: #f2f1ed; padding: 0 2px;
       border-radius: 2px; word-break: break-word; }
pre { background: #f2f1ed; padding: 6pt 8pt; border-radius: 4px; white-space: pre-wrap; font-size: 8.4pt;
      break-inside: avoid; }
pre code { background: none; padding: 0; }
table { border-collapse: collapse; width: 100%; margin: 6pt 0 8pt; font-size: 8.2pt; break-inside: auto; }
tr { break-inside: avoid; }
th, td { border: 1px solid #d9d8d3; padding: 3pt 4pt; text-align: left; vertical-align: top; }
th { background: #f2f1ed; }
img { max-width: 100%; display: block; margin: 8pt auto 2pt; break-inside: avoid; }
p:has(> img) { break-inside: avoid; break-after: avoid; }
p > em:only-child { display: block; font-size: 8.8pt; color: #4a4946; margin: 0 6% 10pt; }
blockquote { border-left: 3px solid #d9d8d3; margin: 0; padding-left: 8pt; color: #4a4946; }
hr { border: none; border-top: 1px solid #d9d8d3; margin: 12pt 0; }
"""


def find_chrome() -> str:
    for candidate in CHROME_CANDIDATES:
        if Path(candidate).exists() or shutil.which(candidate):
            return candidate
    raise SystemExit("Google Chrome / Chromium not found; install one or print the HTML manually.")


def to_html(source: Path) -> str:
    """Markdown to a standalone HTML page whose relative links resolve against the source's folder."""
    body = markdown.markdown(source.read_text(encoding="utf-8"), extensions=["extra", "sane_lists"])
    base = source.parent.resolve().as_uri() + "/"
    return (f"<!doctype html><html><head><meta charset='utf-8'><base href='{base}'>"
            f"<title>{source.stem}</title><style>{CSS}</style></head><body>{body}</body></html>")


def export(source: Path = SOURCE, output: Path = OUTPUT) -> Path:
    with tempfile.TemporaryDirectory() as tmp:
        html = Path(tmp) / f"{source.stem}.html"
        html.write_text(to_html(source), encoding="utf-8")
        subprocess.run([find_chrome(), "--headless=new", "--disable-gpu", "--no-pdf-header-footer",
                        "--allow-file-access-from-files", f"--print-to-pdf={output.resolve()}", html.as_uri()],
                       check=True, capture_output=True)
    return output


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--source", type=Path, default=SOURCE)
    parser.add_argument("--output", type=Path, default=OUTPUT)
    args = parser.parse_args()
    print(f"Wrote {export(args.source, args.output)}")


if __name__ == "__main__":
    main()
