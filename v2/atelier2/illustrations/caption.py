"""Typeset a request on the paper margin without eliding its final code."""

from math import cos, sin, tau
import os
from pathlib import Path

from PIL import ImageFont

from .ink import Canvas, WIDTH, SCALE, mix


MARGIN = 160
_LEFT = 160
_WIDTH = (WIDTH - _LEFT - 48) * SCALE
_END = "。！？、，：；）】》」』’”％,.!?:;)]}"
_OPEN = "（【《「『‘“([{"


def font_paths() -> tuple[Path, ...]:
    f = Path(os.environ.get("SystemRoot", r"C:\Windows")) / "Fonts" / "msyh.ttc"
    if (not f.is_absolute() or not f.drive.endswith(":") or ".." in f.parts
            or not f.is_file()):
        raise FileNotFoundError("未找到系统字体 Microsoft YaHei (msyh.ttc)，请检查中文字体。")
    # Preflight when the caller pins its dependencies, before a release can be
    # activated with corrupt data or a substitute that cannot display Chinese.
    try:
        face = _font(f, 24)
        absent = bytes(face.getmask("\uffff"))
        if any(bytes(face.getmask(ch)) == absent for ch in "图书馆晴汐A7"):
            raise ValueError("字体缺少中文样字。")
    except (OSError, ValueError) as exc:
        raise OSError("系统字体 msyh.ttc 损坏或缺少中文样字，请检查字体安装。") from exc
    return (f,)


def _font(path, size):
    # FreeTypeFont opens the exact file. Do not search for similarly named fonts.
    try:
        return ImageFont.FreeTypeFont(str(path), size * SCALE, index=0,
                                      layout_engine=ImageFont.Layout.BASIC)
    except OSError as exc:
        raise ValueError("无法读取系统字体 msyh.ttc，请检查字体是否完整。") from exc


def _is_token(ch):
    return ch.isascii() and (ch.isalnum() or ch in "_-.")


def _wrap(text, advance, limit):
    rows = []
    for paragraph in text.split("\n"):
        if not paragraph:
            rows.append("")
        while paragraph:
            w, cut = 0, len(paragraph)
            for i, ch in enumerate(paragraph):
                w += advance[ch]
                if w > limit:
                    cut = i
                    # Avoid stranding punctuation, or splitting an ordinary short code.
                    while cut > 0 and (paragraph[cut] in _END or paragraph[cut-1] in _OPEN
                                       or (_is_token(paragraph[cut]) and _is_token(paragraph[cut-1]))):
                        cut -= 1
                    if not cut:
                        cut = i
                    break
            cut = max(1, cut)
            rows.append(paragraph[:cut])
            paragraph = paragraph[cut:]
    return rows


def _balance(text, advances, rows):
    """Avoid leaving a dangling word or code at the end of a postcard."""
    if len(rows) < 2 or "\n" in text:
        return rows
    target = sum(advances[ch] for ch in text) / len(rows)
    for allowance in (1.02, 1.05, 1.09, 1.13, 1.18):
        limit = min(_WIDTH, target * allowance)
        proposal = _wrap(text, advances, limit)
        if len(proposal) == len(rows):
            return proposal
    return rows


def _layout(text, path):
    text = text.replace("\r\n", "\n").replace("\r", "\n").replace("\t", " ")
    sizes = (40, 37, 34, 31, 28, 26, 24, 22, 20, 17, 15)
    probe = _font(path, 24)
    missing = bytes(probe.getmask("\uffff"))
    # Missing glyphs should never collapse e.g. two distinct emoji into the same box.
    absent = {ch for ch in set(text) if ch != "\n" and bytes(probe.getmask(ch)) == missing}
    for candidate in (text, text.replace("\n", " ")):
        if candidate.count("\n") > 3:
            continue
        for size in sizes:
            face = _font(path, size)
            advances = {ch: round(size * SCALE * 1.24) if ch in absent else face.getlength(ch)
                        for ch in set(candidate) if ch != "\n"}
            rows = _wrap(candidate, advances, _WIDTH)
            if len(rows) > 4 or size * (1 + (len(rows)-1)*1.31) > 126:
                continue
            # Prefer a slightly smaller line to one very short final line.
            if len(rows) == 2 and "\n" not in candidate:
                length = sum(advances[ch] for ch in candidate)
                if length < 1.19 * _WIDTH and size > 26:
                    continue
            return face, size, advances, absent, _balance(candidate, advances, rows)
    raise ValueError("排版空间不足，请缩短请求文字。")


def _seal(c, p, scene):
    x, y = 80, MARGIN / 2
    color = mix(p.accent, p.wood, .34)
    c.dot(color, x, y, 41)
    c.dot(p.paper, x, y, 39.5)
    for i in range(44):
        a = i*tau/44
        c.dot(color, x+35*cos(a), y+35*sin(a), 1)
    if scene == "library":
        c.curve(color, 2, (58, 71), (66, 69, 75, 72, 80, 76),
                (86, 72, 94, 69, 102, 71), (102, 95), (90, 94, 86, 95, 80, 98),
                (74, 95, 68, 94, 58, 95), (58, 71))
        c.line(color, 2, (80, 76), (80, 98))
        c.poly(color, (88, 73), (94, 72), (94, 86), (91, 83), (88, 86))
        c.spark(color, 80, 61, 5)
    elif scene == "coast":
        c.poly(color, (62, 88), (77, 62), (77, 88))
        c.poly(color, (81, 88), (81, 68), (98, 88))
        c.poly(color, (58, 91), (102, 91), (96, 97), (65, 97))
        c.spark(color, 95, 66, 4)
    else:
        c.shape(color, (82, 58), (54, 62, 57, 99, 83, 99),
                (94, 98, 101, 91, 102, 81), (91, 92, 68, 79, 82, 58))
        c.spark(color, 93, 67, 6)
    c.line(mix(p.wood, p.paper, .56), 1, (141, 49), (141, 111))


def caption(text, scene, palette):
    path, = font_paths()
    font, size, advances, absent, rows = _layout(text, path)
    c = Canvas(WIDTH, MARGIN)
    c.box(palette.paper, 0, 0, WIDTH, MARGIN)
    _seal(c, palette, scene)
    mini = _font(path, max(6, int(size * .41))) if absent else None
    step = round(1.31 * size * SCALE)
    y = round((MARGIN/2 + .35*size) * SCALE - (len(rows)-1)*step/2)
    for row in rows:
        x = _LEFT*SCALE
        for ch in row:
            w = advances[ch]
            if ch in absent:
                top = y - round(size*SCALE*.82)
                c.pen.rectangle((x+2, top, x+w-3, top+size*SCALE), outline=palette.wood, width=2)
                digits = f"{ord(ch):06X}"
                for i in range(2):
                    c.pen.text((x+w//2, top+round((.24+i*.47)*size*SCALE)), digits[i*3:i*3+3],
                               font=mini, anchor="mm", fill=palette.ink)
            else:
                c.pen.text((x, y), ch, font=font, anchor="ls", fill=palette.ink)
            x += w
        y += step
    return c.finish()
