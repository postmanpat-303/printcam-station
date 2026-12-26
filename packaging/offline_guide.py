"""Bundle the same connection guide as a portable, offline HTML file.

Uses just Python's standard library. Run after generating the public preview and
setup images. No access to application settings, windows, devices or networks.
"""

import base64
import hashlib
import html
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DOCS = ROOT / "docs"


def encoded(data):
    return base64.b64encode(data).decode("ascii")


def asset(name, mime):
    return f"data:{mime};base64," + encoded((DOCS / name).read_bytes())


def source(text):
    return "'sha256-" + encoded(hashlib.sha256(text.encode("utf-8")).digest()) + "'"


def bundle():
    def read(name):
        return (DOCS / name).read_text(encoding="utf-8")

    content = read("connect.html")
    examples = sorted(DOCS.glob("setup-*.jpg"))
    examples.extend(DOCS / name for name in ("preview-0.jpg", "details.jpg", "layers.jpg"))
    images = {item.stem: asset(item.name, "image/jpeg") for item in examples}
    script = '"use strict";\nglobalThis.embeddedExamples=' + json.dumps(images) + ";\n" + read("connect.js")
    css = read("site.css") + "\n" + read("connect.css")
    for font in ("Inter.ttf", "IBMPlexMono-Medium.ttf"):
        css = css.replace(f"url({font})", "url(" + asset(font, "font/ttf") + ")")
    credits = "\n\n".join(read(name) for name in ("Inter-OFL.txt", "IBMPlexMono-OFL.txt", "Lucide.txt"))
    css += "\n#credits{padding:10px 0 25px;color:var(--muted);font-size:13px}#credits pre{white-space:pre-wrap;overflow-wrap:anywhere}@media print{#credits{display:none}}"
    content = content.replace("mark.svg", asset("mark.svg", "image/svg+xml"))
    replacements = {
        """script-src 'self'; style-src 'self'; font-src 'self'; img-src 'self'""": f"script-src {source(script)}; style-src {source(css)}; font-src data:; img-src data:",
        '<link rel="stylesheet" href="site.css">': "<style>" + css + "</style>",
        '<link rel="stylesheet" href="connect.css">': "",
        '<script defer src="connect.js"></script>': "",
        "</body>": "<script>" + script + "</script>\n</body>",
        '<footer class="shell">': '<details class="shell" id="credits"><summary>Font and icon licences</summary><pre>'
        + html.escape(credits)
        + '</pre></details>\n  <footer class="shell">',
    }
    for old, new in replacements.items():
        if content.count(old) != 1:
            raise ValueError(f"Check the connection guide markup for {old!r}")
        content = content.replace(old, new)
    return content


if __name__ == "__main__":
    path = ROOT / "build" / "Connection guide.html"
    path.parent.mkdir(exist_ok=True)
    path.write_text(bundle(), encoding="utf-8", newline="\n")
    print("Wrote", path.name, path.stat().st_size, "bytes")
