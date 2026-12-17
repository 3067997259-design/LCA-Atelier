"""Small, offline SVG drawing vocabulary. Strings are produced by the local art modules."""

from __future__ import annotations
import sys
from io import BytesIO
from html import escape
from PIL import Image
from ..common import ROOT

if (ROOT / ".local/d-draw").is_dir():
    sys.path.insert(0, str(ROOT / ".local/d-draw"))
import resvg_py as svg_engine


def number(n):
    return str(round(n, 4)) if type(n) is float else str(n)


def color(c):
    if not c:
        return "none"
    if c.startswith("@"):
        return "url(#" + c[1:] + ")"
    if c.startswith("#"):
        return c
    if len(c) in (3, 6) and all(x in "0123456789abcdefABCDEF" for x in c):
        return "#" + c
    raise ValueError(c)


def style(fill, line, w=1, alpha=1):
    return (
        ' fill="'
        + color(fill)
        + '"'
        + (
            ' stroke="' + color(line) + '" stroke-width="' + number(w) + '"'
            if line and w
            else ""
        )
        + (' opacity="' + number(alpha) + '"' if alpha != 1 else "")
    )


def p(d, f=None, s=None, w=1, o=1):
    return '<path d="' + d + '"' + style(f, s, w, o) + "/>"


def l(d, s, w=1, o=1):  # noqa: E743 - SVG line shorthand
    return p(d, None, s, w, o)


def e(x, y, a, b, f, s=None, w=1, o=1):
    return (
        f'<ellipse cx="{number(x)}" cy="{number(y)}" rx="{number(a)}" ry="{number(b)}"'
        + style(f, s, w, o)
        + "/>"
    )


def c(x, y, r, f, s=None, w=1, o=1):
    return e(x, y, r, r, f, s, w, o)


def rect(x, y, w, h, f, s=None, sw=1, r=0, o=1):
    return (
        f'<rect x="{number(x)}" y="{number(y)}" width="{number(w)}" height="{number(h)}" rx="{r}"'
        + style(f, s, sw, o)
        + "/>"
    )


def g(txt, tf="", o=1, extra=""):
    return (
        "<g"
        + (' transform="' + tf + '"' if tf else "")
        + (' opacity="' + number(o) + '"' if o != 1 else "")
        + extra
        + ">"
        + txt
        + "</g>"
    )


def at(txt, x=0, y=0, sx=1, sy=None, angle=0):
    if sy is None:
        sy = sx
    return g(
        txt,
        f"translate({number(x)} {number(y)}) rotate({number(angle)}) scale({number(sx)} {number(sy)})",
    )


def clip(uid, d, txt):
    return (
        '<defs><clipPath id="'
        + uid
        + '"><path d="'
        + d
        + '"/></clipPath></defs>'
        + g(txt, extra=' clip-path="url(#' + uid + ')"')
    )


def split(seq):
    return "".join(p(*args) for args in seq)


def strokes(seq):
    return "".join(l(*args) for args in seq)


def star(x, y, size, f, rot=0):
    return at(
        p("M0 -1 Q.06 -.08 .79 0 Q.06 .08 0 1 Q-.06 .08 -.79 0 Q-.06 -.08 0 -1Z", f),
        x,
        y,
        size,
        None,
        rot,
    )


def stops(seq):
    return "".join(
        f'<stop offset="{pos}" stop-color="{color(col)}" stop-opacity="{o[0] if o else 1}"/>'
        for pos, col, *o in seq
    )


def grad(uid, *colors, axis=(0, 0, 0, 1)):
    a, b, c0, d = axis
    st = (
        colors
        if not isinstance(colors[0], str)
        else [(i / (len(colors) - 1), v) for i, v in enumerate(colors)]
    )
    return (
        f'<linearGradient id="{uid}" x1="{a}" y1="{b}" x2="{c0}" y2="{d}">'
        + stops(st)
        + "</linearGradient>"
    )


def rad(uid, *colors, org=(0.5, 0.5, 0.5)):
    x, y, r = org
    return (
        f'<radialGradient id="{uid}" cx="{x}" cy="{y}" r="{r}">'
        + stops(colors)
        + "</radialGradient>"
    )


def svg(frame, body, defs="", scale=1):
    x, y, w, h = frame
    return f'<svg xmlns="http://www.w3.org/2000/svg" width="{int(round(w * scale))}" height="{int(round(h * scale))}" viewBox="{x} {y} {w} {h}" stroke-linejoin="round" stroke-linecap="round"><defs>{defs}</defs>{body}</svg>'


def raster(src, zoom=1):
    if any(
        v in src.lower()
        for v in (
            "<script",
            "href=",
            "<!entity",
            "<!doctype",
            "<foreign",
            "<image",
            "@import",
        )
    ):
        raise ValueError("Internal vector recipes only")
    b = svg_engine.svg_to_bytes(svg_string=src, skip_system_fonts=True, zoom=zoom)
    with Image.open(BytesIO(b)) as im:
        return im.convert("RGBA")


def save_art(folder, key, frame, parts, defs="", scale=1, keep=True):
    body = "".join(
        g(body, extra=' id="part-' + escape(name) + '"') for name, body in parts if body
    )
    src = svg(frame, body, defs, scale)
    if keep:
        (folder / (key + ".svg")).write_text(src, encoding="utf8")
    im = raster(src)
    im.save(folder / (key + ".png"), compress_level=4)
    return im


def on_white(im, color0="white"):
    sheet = Image.new("RGBA", im.size, color0)
    sheet.alpha_composite(im)
    return sheet.convert("RGB")
