"""Rebuild the icons and installer artwork from local vector sources. Run from repository root."""

import io
import math
import os
import sys
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont
from PySide6.QtCore import QBuffer, QIODevice, Qt
from PySide6.QtGui import QGuiApplication, QImage, QPainter
from PySide6.QtSvg import QSvgRenderer

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from station.branding import mark_svg, shape  # noqa: E402
from station.themes import DEFAULT_THEME, THEMES  # noqa: E402

ASSETS = ROOT / "assets"
DOCS = ROOT / "docs"
MEDIA = ROOT / "packaging/media"
PREVIEW = ROOT / "build/art"
TEAL = "#62e7c2"


def vector(mark, w, h=None):
    h = h or w
    engine = QSvgRenderer(mark.encode("utf-8"))
    if not engine.isValid():
        raise ValueError("Invalid SVG")
    out = QImage(w * 3, h * 3, QImage.Format_ARGB32_Premultiplied)
    out.fill(Qt.GlobalColor.transparent)
    qp = QPainter(out)
    qp.setRenderHint(QPainter.Antialiasing, True)
    engine.render(qp)
    qp.end()
    buf = QBuffer()
    buf.open(QIODevice.WriteOnly)
    if not out.save(buf, "PNG"):
        raise RuntimeError("Could not encode vector artwork")
    return (
        Image.open(io.BytesIO(buf.data().data())).convert("RGBA").resize((w, h), Image.Resampling.LANCZOS)
    )


def lens(size, theme=DEFAULT_THEME, installer=False, mac=False):
    return vector(mark_svg(theme, small=size <= 32, installer=installer, mac=mac), size)


def draw_text(canvas, x, y, s, sz, ink="#f5f8fc", weight=600, anchor="la", mono=False):
    font = ImageFont.truetype(
        str(ASSETS / "fonts" / ("IBMPlexMono-Medium.ttf" if mono else "Inter.ttf")), sz
    )
    if not mono:
        font.set_variation_by_axes([24, weight])
    ImageDraw.Draw(canvas).text((x, y), s, font=font, fill=ink, anchor=anchor)


def render_icons():
    sizes = (16, 20, 24, 32, 40, 48, 64, 96, 128, 256)
    for install in (False, True):
        frames = [lens(n, installer=install) for n in sizes]
        dst = MEDIA / "Setup.ico" if install else ASSETS / "icon.ico"
        frames[-1].save(dst, format="ICO", sizes=[f.size for f in frames], append_images=frames[:-1])
        im = Image.open(dst)
        if sorted(im.ico.sizes()) != [f.size for f in frames] or any(
            im.ico.getimage(f.size).convert("RGBA").tobytes() != f.tobytes() for f in frames
        ):
            raise RuntimeError(f"Incorrect icon frames in {dst.name}")
    lens(1024, mac=True).save(
        ASSETS / "icon.icns",
        format="ICNS",
        append_images=[lens(i, mac=True) for i in [16, 32, 64, 128, 256, 512]],
    )
    lens(1024).save(ASSETS / "icon.png")
    (DOCS / "mark.svg").write_text(mark_svg(DEFAULT_THEME) + "\n", encoding="utf-8")
    board = Image.new("RGBA", (1110, 494), "#12171f")
    board.alpha_composite(lens(362), (40, 32))
    draw_text(board, 59, 433, "PRINTCAM STATION", 21, TEAL, mono=True)
    for i, t in enumerate(THEMES.values()):
        board.alpha_composite(lens(75, t), (441 + 80 * i, 37))
    board.alpha_composite(lens(193, installer=True), (435, 153))
    board.alpha_composite(lens(193, mac=True), (660, 153))
    board.alpha_composite(lens(163), (887, 168))
    for j, name in enumerate(("Windows setup", "macOS", "Linux")):
        draw_text(board, 532 + 219 * j, 365, name, 18, anchor="mm")
    for x, bg in [(440, "#090d11"), (762, "#e2ebef")]:
        ImageDraw.Draw(board).rounded_rectangle([x, 401, x + 303, 466], 10, fill=bg)
        for i, k in enumerate((16, 20, 24, 32, 40, 48)):
            board.alpha_composite(lens(k), (x + 31 + 47 * i - k // 2, 433 - k // 2))
    board.convert("RGB").save(PREVIEW / "icons.png")


def contours(w, h, origin, depth, amplitude, colour="#68fbd0", opacity=0.7):
    """A filament-like series of unbroken lines, drawn directly in the target artboard."""
    curves = []
    for i in range(52):
        u = i / 51
        pts = []
        for n in range(127):
            x = n * w / 126
            a = (n / 126) * math.tau
            y = (
                origin
                + depth * u
                + amplitude
                * (
                    0.7 * math.sin(1.02 * a - u * 3 - 0.5)
                    + 0.22 * math.sin(a * 1.7 + u * 5 - 2)
                    + 0.18 * math.cos(1.5 * a - 2 * u)
                )
            )
            pts.append(f"{x:.2f},{y:.2f}")
        curves.append(
            f'<polyline points="{" ".join(pts)}" stroke="{colour}" stroke-opacity="{opacity * (1 - 0.82 * u)}" stroke-width="{max(0.68, min(w, h) * 0.0032)}" fill="none"/>'
        )
    return "".join(curves)


def backdrop(w, h, dark=True):
    bg = "#0b1521" if dark else "#eaf3f6"
    glow = "#135064" if dark else "#c1fbee"
    return f"""<svg xmlns="http://www.w3.org/2000/svg" width="{w}" height="{h}" viewBox="0 0 {w} {h}">
        <defs>
        <radialGradient id="glow" cx=".35" cy=".29" r=".72">
        <stop stop-color="{glow}"/><stop offset=".87" stop-color="{bg}"/>
        </radialGradient>
        <pattern id="grid" x="0" y="0" width="12" height="12" patternUnits="userSpaceOnUse">
            <circle cx="6" cy="6" r=".7" fill="#87cfe4" fill-opacity=".29"/>
        </pattern></defs>
        <rect width="{w}" height="{h}" fill="url(#glow)"/>
        """


def installer_media():
    # 3x Inno Setup side illustration. All words in the installer itself are native text.
    dots = "".join(
        f'<circle cx="{x}" cy="{y}" r=".55" fill="#b4eaff" fill-opacity=".16"/>'
        for x in range(10, 164, 12)
        for y in range(13, 291, 12)
    )
    side = (
        backdrop(164, 314)
        + dots
        + contours(164, 314, 228, 104, 23)
        + contours(164, 314, 251, 81, -26, "#74acf7", 0.55)
    )
    side += """
        <g fill="none" stroke="#88efdb" stroke-width=".8" opacity=".8" stroke-linecap="round">
        <path d="M22 76V64Q22 60 26 60H38M126 60H138Q142 60 142 64V76M22 164V176Q22 180 26 180H38M126 180H138Q142 180 142 176V164"/>
        <path d="M76 60H88M76 180H88" opacity=".38"/></g>
        <path d="M50 198H114" stroke="#092434" stroke-width="2.2" stroke-linecap="round"/>
        <path d="M50 198H92" stroke="#68fbd0" stroke-width="2.2" stroke-linecap="round"/>
        <circle cx="92" cy="198" r="2.25" fill="#b3ffea"/></svg>"""
    art = vector(side, 492, 942)
    art.alpha_composite(lens(292), (100, 214))
    art.convert("RGB").save(MEDIA / "wizard.png", optimize=True)
    lens(196).save(MEDIA / "wizard-small.png", optimize=True)
    # Finder adds the real app and Applications icons at (162,205) and (518,205).
    mac = backdrop(680, 380, False)
    mac += contours(680, 380, 348, 79, 22, "#35a598", 0.62) + contours(
        680, 380, 353, 74, -19, "#71a3f6", 0.58
    )
    mac += """<g fill="none" stroke="#77aeb6" stroke-width="1.25" stroke-dasharray="2 6" stroke-linecap="round">
      <path d="M241 205H294M386 205H439"/></g>
      <rect x="304" y="183" width="72" height="44" rx="22" fill="#0b333b"/>"""
    mac += f'<g transform="translate(321 186) scale(1.583)" stroke="{TEAL}" stroke-width="1.95" stroke-linejoin="round" stroke-linecap="round" fill="none">{shape("next", TEAL)}</g></svg>'
    art = vector(mac, 1360, 760)
    draw_text(art, 680, 113, "PrintCam Station", 70, "#0e2031", 746, "mm")
    draw_text(art, 680, 197, "Drag the app into Applications to install.", 35, "#314e5b", 477, "mm")
    art = art.convert("RGB")
    art.save(MEDIA / "install@2x.png", optimize=True, dpi=(144, 144))
    art.resize((680, 380), Image.Resampling.LANCZOS).save(
        MEDIA / "install.png", optimize=True, dpi=(72, 72)
    )


if __name__ == "__main__":
    os.environ["QT_QPA_PLATFORM"] = "offscreen"
    app = QGuiApplication([])
    MEDIA.mkdir(parents=True, exist_ok=True)
    PREVIEW.mkdir(parents=True, exist_ok=True)
    render_icons()
    installer_media()
