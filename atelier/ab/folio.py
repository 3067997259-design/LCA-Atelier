"""Contact sheets for the report. Only uniform scaling and crop windows."""

import time

from PIL import Image, ImageDraw, ImageFont

from .session import WORK, save, seal, scoped, utc, check
from .focus import HOME, subjects
from .blind import reveal as answers

PAPER = "#f7f5ee"
INK = "#213f3e"
RUST = "#924c36"
NEAR = "#5d6a69"
FONT = "C:/Windows/Fonts/msyh"


def write(draw, xy, words, size=22, colour=INK, bold=False, anchor="la"):
    font = ImageFont.truetype(FONT + ("bd" if bold else "") + ".ttc", size)
    draw.text(xy, words, font=font, fill=colour, anchor=anchor)


def contact(images, width, cols):
    rows = (len(images) + cols - 1) // cols
    gap = 12
    sheet = Image.new("RGB", (gap + cols * (width + gap), gap + rows * (width + gap)), PAPER)
    for i, item in enumerate(images):
        check(item.width == item.height, "Expected registered square crops")
        loc = (gap + (i % cols) * (width + gap), gap + (i // cols) * (width + gap))
        sheet.paste(item.resize((width, width), Image.Resampling.LANCZOS), loc)
    return sheet


def box(stats):
    cx, cy = stats["mid"]
    w = round(stats["distance"] * 2.74)
    x = max(0, min(round(cx - w / 2), 1024 - w))
    y = max(0, min(round(cy - w * 0.425), 1024 - w))
    return (x, y, x + w, y + w)


def clip(src, window):
    with Image.open(src) as im:
        check(im.size == (1024, 1024), "Not a complete portrait")
        return im.convert("RGB").crop(window)


def gallery(tag):
    dest = scoped(WORK / "review", tag)
    dest.mkdir(parents=True, exist_ok=False)
    t0 = time.monotonic()
    boxes = {}
    masks = {}
    keys = answers("A2")
    formal = "A2-Q0-2718"
    example = "A2-Q1-2718"
    for k, _, s in subjects():
        r = box(s)
        boxes[k] = r
        a = dest / k
        a.mkdir()
        older = HOME / "second-take" / k
        newer = HOME / "cast-01" / k
        sources = {
            "before": older / "listen.png",
            "prior-rest": older / "relief.png",
            "prior-down": older / "down.png",
            "initial": WORK / "portraits" / k / "portrait.png",
            **{
                f: newer / (f + ".png")
                for f in [
                    "listen",
                    "first",
                    "down",
                    "last",
                    "blink",
                    "air",
                    "relief",
                    "rest",
                    "warm",
                    "small_smile",
                    "reply",
                    "reading_smile",
                    "shape-difference",
                    "relief-difference",
                ]
            },
        }
        if k == formal:
            for g in ("eyes", "relief"):
                for arm in ("flat", "layers"):
                    key = g + "-" + arm + "-3141"
                    sources[key] = WORK / "transfer" / key / "edit.png"
        if k == example:
            sources.update(
                {
                    "gap": HOME / "cheeks-01" / (k + "-gap.png"),
                    "narrow": HOME / "cheeks-01" / (k + "-slim10.png"),
                    "short": HOME / "cheeks-01" / (k + "-rise11.png"),
                    "max": HOME / "jaw-01" / (k + "-max.png"),
                    "early": HOME / "doze-01" / (k + "-blink.png"),
                }
            )
        if k == "A2-Q2-3141":
            sources.update({"error": HOME / "speech-01" / (k + "-speak.png")})
        masks[k] = {name: p.relative_to(WORK).as_posix() for name, p in sources.items()}
        for label, src in sources.items():
            clip(src, r).save(a / (label + ".png"))

    def one(k, label):
        return Image.open(dest / k / (label + ".png")).convert("RGB")

    for name, parts in [
        ("all", ["before", "listen", "down", "blink", "warm"]),
        ("eyes", ["before", "listen"]),
    ]:
        groups = sorted(boxes, key=lambda k: keys[k]["label"])
        views = [one(k, v) for k in groups for v in parts]
        sheet = contact(views, 236 if name == "all" else 205, 5 if name == "all" else 6)
        sheet.save(dest / (name + ".png"))
    for k in (formal, example):
        panels = [one(k, v) for v in ["listen", "first", "down", "blink", "relief", "warm"]]
        contact(panels, 368, 3).save(dest / (k + "-six.png"))
    h = 100
    cols = 3
    side = 408
    margin = 30
    gap = 12
    width = margin * 2 + cols * side + (cols - 1) * gap
    sheet = Image.new("RGB", (width, h + 2 * (side + 55) + 32), PAPER)
    draw = ImageDraw.Draw(sheet)
    write(draw, (margin, 19), "同一张脸，换一眼神", 32, bold=True)
    write(draw, (width - margin, 26), "晴汐   /   脸型修订与续画", 20, RUST, anchor="ra")
    write(
        draw, (margin, 69), "每一行都在同一画布上等比例裁切。先看内眼角的距离，再看脸颊与下巴。", 18, NEAR
    )
    for y, (k, method) in enumerate([(example, "修订示例"), (formal, "正式父稿")]):
        for i, (label, title) in enumerate(
            [("before", "调整前"), ("listen", "眼距与轮廓修订后"), ("warm", "沿用新底稿 · 闭眼笑")]
        ):
            pos = (margin + i * (gap + side), h + y * (side + 55))
            im = one(k, label).resize((side, side), Image.Resampling.LANCZOS)
            sheet.paste(im, pos)
            write(draw, (pos[0] + 3, pos[1] + side + 10), title, 20, INK, True)
            if i == 0:
                write(
                    draw,
                    (pos[0] + side - 3, pos[1] + side + 12),
                    keys[k]["label"] + " · " + method,
                    17,
                    RUST,
                    anchor="ra",
                )
    sheet.save(dest / "comparison.png")
    save(
        dest / "windows.json",
        dict(
            at=utc(),
            seconds=time.monotonic() - t0,
            method="constant crops per actor",
            boxes=boxes,
            source=masks,
        ),
    )
    seal(dest)
    print(dest.name, len(boxes))


if __name__ == "__main__":
    import sys

    gallery(sys.argv[1])
