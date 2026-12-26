"""Local vector assets. Lucide and Feather artwork is credited in licences/Lucide.txt."""

import json

from .catalog import ROOT

ART = json.loads((ROOT / "assets/lucide.json").read_text(encoding="utf-8"))["icons"]


def shape(name, color):
    return ART[name]["body"].replace("currentColor", color)


def symbol(name, color, weight=1.85):
    return (
        f'<svg xmlns="http://www.w3.org/2000/svg" width="24" height="24" viewBox="0 0 24 24" fill="none" stroke="{color}" '
        f'stroke-width="{weight}" stroke-linecap="round" stroke-linejoin="round">{shape(name, color)}</svg>'
    )


def tint(rgb, dst, amount):
    def channel(i):
        base, target = (int(s[i : i + 2], 16) for s in (rgb, dst))
        return f"{round(base + (target - base) * amount):02x}"

    return "#" + "".join(channel(i) for i in (1, 3, 5))


def mark_svg(theme, *, small=False, installer=False, mac=False):
    """The camera surrounds Lucide's Layers glyph. Large icons show the lens edge and activity LED."""
    c = theme.accent
    pale = tint(c, "#ffffff", 0.57)
    bright = tint(c, "#ffffff", 0.23)
    shade = tint(c, "#00385e", 0.49)
    deep = tint(c, "#081826", 0.77)
    ink = "#081523"
    lens = shape("install" if installer else "layers", c)
    fill = "none" if installer else "url(#layers)"
    if not installer:
        lens = lens.replace("<path", f'<path fill="{fill}"', 1)
    margin = 30 if mac else 6
    factor = (256 - 2 * margin) / 244
    markings = ""
    if not small:
        markings = f"""
        <path d="M25 51Q35 16 72 16L180 16" stroke="#fff" stroke-opacity=".44" stroke-width="2.2" fill="none" stroke-linecap="round"/>
        <ellipse cx="128" cy="135" rx="88" ry="88.5" fill="#04111a" fill-opacity=".29"/>
        <circle cx="128" cy="129" r="87" fill="url(#rim)" stroke="{shade}" stroke-width="1"/>
        <circle cx="128" cy="129" r="84" fill="#071624"/>
        <circle cx="128" cy="129" r="79.5" fill="url(#barrel)"/>
        <circle cx="128" cy="129" r="75" fill="none" stroke="#bfe7ff" stroke-opacity=".26" stroke-width="5.6" stroke-dasharray="1.4 4.49"/>
        <circle cx="128" cy="129" r="70.5" fill="{ink}" stroke="#010d18" stroke-width="2.5"/>
        <circle cx="128" cy="129" r="64" fill="none" stroke="url(#rim)" stroke-width="2.4"/>
        <circle cx="206" cy="48" r="13" fill="{deep}" stroke="{pale}" stroke-width="1.8"/>
        <circle cx="206" cy="48" r="8" fill="url(#light)"/>
        <path d="M203 44.6q2-1.6 4-1.1" fill="none" stroke="#fff" stroke-opacity=".76" stroke-linecap="round" stroke-width="2.1"/>"""
    else:
        markings = f'<circle cx="128" cy="129" r="92" fill="{ink}"/>'
    s = 5.45 if small else 4.16
    return f"""<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 256 256" width="256" height="256">
    <!-- Layer or arrow artwork from Lucide. See licences/Lucide.txt. -->
    <defs>
      <linearGradient id="case" x1="0" y1="0" x2=".95" y2="1">
        <stop stop-color="{pale}"/><stop offset=".34" stop-color="{bright}"/>
        <stop offset=".58" stop-color="{c}"/><stop offset="1" stop-color="{shade}"/>
      </linearGradient>
      <linearGradient id="layers" x1="0" y1="0" x2=".65" y2="1">
        <stop stop-color="{pale}"/><stop offset="1" stop-color="{c}"/>
      </linearGradient>
      <linearGradient id="rim" x1=".2" y1="0" x2=".8" y2=".98">
        <stop stop-color="#f8ffff"/><stop offset=".21" stop-color="#95b9c9"/>
        <stop offset=".38" stop-color="#304659"/><stop offset=".76" stop-color="#10192a"/>
        <stop offset=".94" stop-color="#b5cede"/><stop offset="1" stop-color="#475462"/>
      </linearGradient>
      <linearGradient id="barrel" x1=".1" y1="0" x2=".85" y2="1">
        <stop stop-color="#4f6472"/><stop offset=".45" stop-color="#151e2f"/>
        <stop offset=".68" stop-color="#0e1625"/><stop offset="1" stop-color="#213842"/>
      </linearGradient>
      <radialGradient id="glass" cx=".62" cy=".4" r=".72">
        <stop stop-color="#0d1930"/><stop offset=".55" stop-color="#071424"/>
        <stop offset=".87" stop-color="{deep}"/><stop offset="1" stop-color="#060f1a"/>
      </radialGradient>
      <radialGradient id="light" cx=".32" cy=".29" r=".79">
        <stop stop-color="#fff5c9"/><stop offset=".39" stop-color="#ff815e"/><stop offset="1" stop-color="#fa334c"/>
      </radialGradient>
    </defs>
    <g transform="translate({margin} {margin}) scale({factor}) translate(-6 -6)">
    <rect x="6" y="6" width="244" height="244" rx="58" fill="{deep}"/>
    <rect x="6" y="6" width="244" height="240" rx="58" fill="{shade}"/>
    <rect x="6" y="6" width="244" height="235" rx="58" fill="url(#case)"/>
    <rect x="7.5" y="7.5" width="241" height="232" rx="56" fill="none" stroke="{pale}" stroke-opacity=".54" stroke-width="2.5"/>
    {markings}
    <circle cx="128" cy="129" r="{77 if small else 62}" fill="url(#glass)"/>
    <g transform="translate(128 129) scale({s}) translate(-12 -12)" fill="none" stroke="{c}" stroke-width="{2.9 if small or installer else 2.45}" stroke-linejoin="round" stroke-linecap="round">{lens}</g>
    </g></svg>"""
