"""Print board. Positions are in print pixels, swatches sampled on the actual front view."""

from PIL import Image, ImageDraw
from .turn import font
from .face import EMOTIONS, LABELS
from .portrait import project
from .motion_test import interchange
from ..common import new_run, save, read, seal, verify, digest
from ..c_measure import evidence, need
import argparse

PAPER = "#fffaf1"
NAVY = "#26304b"
SOFT = "#796861"
SEA = "#507b83"
GOLD = "#d39c62"
RULE = "#ddcfc2"
SIZE = (4320, 2700)
SAMPLES = {
    "hair": (51, 27),
    "skin": (-12, 424),
    "iris": (28, 134),
    "clip": (-47, 52),
    "ribbon": (114, 25),
    "jacket": (16, 385),
    "collar": (-46, 251),
    "skirt": (-49, 589),
    "sock": (-58, 1055),
    "shoe": (-68, 1131),
}


def swatches(im):
    need(im.size == (1440, 3780), "Scale mismatch")
    samples = {}
    for key, (x, y) in SAMPLES.items():
        a, b = (x + 240) * 3, (y + 78) * 3
        region = im.crop((a - 2, b - 2, a + 3, b + 3))
        values = region.convert("RGBA").split()
        need(values[3].getextrema()[0] > 230, "Swatch on background " + key)
        mid = [sorted(v.tobytes())[12] for v in values[:3]]
        samples[key] = dict(pixel=[a, b], hex="#" + bytes(mid).hex())
    r, g, b = bytes.fromhex(samples["iris"]["hex"][1:])
    need(g - r >= 25 and g > b, "Iris sampled on reflection")
    return samples


def panel(e, f, out):
    buffers = {}

    def layer(name):
        buf = Image.new("RGBA", SIZE, PAPER if not buffers else (0, 0, 0, 0))
        buffers[name] = buf
        return buf, ImageDraw.Draw(buf)

    def label(x, y, s, z, fc="msyh", color=NAVY, anchor="lm"):
        d.text((x, y), s, font=font(z, fc), fill=color, anchor=anchor)

    def heading(x, y, no, cn, en):
        label(x, y, no, 44, "georgiai", GOLD)
        label(x + 90, y, cn, 44, "msyhbd")
        label(x + 123 + len(cn) * 46, y + 3, en, 28, "georgia", SEA)

    def place(im, x, y, w, h, fill=False):
        scale = (max if fill else min)(w / im.width, h / im.height)
        a, b = round(im.width * scale), round(im.height * scale)
        small = im.convert("RGBA").resize((a, b), Image.Resampling.LANCZOS)
        if fill:
            small = small.crop(
                ((a - w) // 2, (b - h) // 2, (a - w) // 2 + w, (b - h) // 2 + h)
            )
        canvas.alpha_composite(
            small, (x + (w - small.width) // 2, y + (h - small.height) // 2)
        )

    def art(folder, name):
        with Image.open(folder / (name + ".png")) as im:
            return im.convert("RGBA")

    def rule(x, y, right, col=RULE, w=2):
        d.line((x, y, right, y), fill=col, width=w)

    def trim(pic):
        return pic.crop(pic.getbbox())

    def crop(name, bounds):
        frame = art(e, name)
        return frame.crop(
            tuple((v + [240, 78][i % 2]) * 3 for i, v in enumerate(bounds))
        )

    canvas, d = layer("paper")
    d.rectangle((0, 0, 1487, 2700), NAVY)
    d.rectangle((1487, 0, 1504, 2700), "#efbb81")
    rule(1588, 181, 4246)
    rule(1588, 1661, 4246)
    rule(1588, 2574, 4246)
    d.line((3322, 227, 3322, 1608), fill=RULE, width=2)
    d.line((3016, 1718, 3016, 2515), fill=RULE, width=2)
    for height, desc in [
        (0, "00"),
        (128, "眼"),
        (247, "肩"),
        (412, "腰边"),
        (696, "裙边"),
        (812, "膝"),
        (1150, "足"),
    ]:
        y = 297 + round(height * 1.06)
        rule(1610, y, 3275, "#e5dcd3", 2)
        label(1630, y - 20, desc, 22, "msyh", SOFT)
    for i in range(8):
        x, y = 3377 + (i % 2) * 437, 223 + (i // 2) * 358
        d.rounded_rectangle(
            (x, y, x + 409, y + 336), 27, fill=("#f6e6d7", "#e7ebef")[(i + i // 2) % 2]
        )
    canvas, d = layer("illustration")
    place(art(f, "letter"), 0, 0, 1487, 2025)
    canvas, d = layer("turnarounds")
    for i, key in enumerate(("front", "profile", "back")):
        place(art(e, key), 1675 + i * 537, 214, 509, 1336)
    canvas, d = layer("expression-sprites")
    for i, name in enumerate(EMOTIONS):
        x, y = 3377 + (i % 2) * 437, 223 + (i // 2) * 358
        place(art(f, "face-" + name), x + 40, y, 329, 277)
    canvas, d = layer("movement")
    for i, key in enumerate(("journal", "seated", "pivot")):
        x = (1590, 1972, 2546)[i]
        w = (356, 545, 422)[i]
        im = trim(art(f, key))
        bh = (637, 528, 637)[i]
        place(im, x, 2450 - bh, w, bh)
    canvas, d = layer("construction")
    details = [
        crop("front", (-71, 97, 71, 174)),
        crop("back", (-118, -38, 118, 94)),
        art(e, "seams").crop((30, 20, 1050, 482)),
        crop("profile", (-42, 1054, 113, 1159)),
    ]
    for i, im in enumerate(details):
        x, y = 3081 + (i % 2) * 602, 1811 + (i // 2) * 363
        d.rounded_rectangle((x, y, x + 552, y + 258), 30, fill="#f5ebdd")
        place(im, x + 10, y + 3, 532, 252)
    canvas, d = layer("captions")
    label(1588, 107, "01", 44, "georgiai", GOLD)
    label(1675, 107, "全身三视图", 44, "msyhbd")
    label(1930, 112, "MODEL SHEET", 28, "georgia", SEA)
    label(3267, 110, "5.75 头身     /     右侧金色一字夹", 30, "msyh", SOFT, "rm")
    heading(3384, 107, "02", "表情", "EXPRESSIONS")
    for i, name in enumerate(("正面    Front", "右侧    Right", "背面    Back")):
        label(1929 + i * 537, 1583, name, 34, "msyh", NAVY, "mm")
    for i, name in enumerate(LABELS):
        x, y = 3377 + (i % 2) * 437, 223 + (i // 2) * 358
        label(x + 204, y + 304, name, 29, "msyhbd", NAVY, "mm")
    heading(1589, 1730, "03", "日常动作", "IN MOTION")
    heading(3085, 1730, "04", "局部设定", "DETAILS")
    for x, name in zip((1769, 2243, 2755), ("抱书", "坐姿", "拢发"), strict=True):
        label(x, 2503, name, 33, "msyhbd", NAVY, "mm")
    for i, name in enumerate(
        ("海玻璃色虹膜", "后上方半扎系结", "背领结构 · 移开发束", "单扣圆头鞋")
    ):
        x, y = 3081 + (i % 2) * 602, 1811 + (i // 2) * 363
        label(x + 275, y + 305, name, 29, "msyh", NAVY, "mm")
    label(
        1590,
        2632,
        "L C A      /      A T E L I E R                                  CHARACTER   STUDY     01",
        28,
        "georgia",
        SEA,
    )
    label(4241, 2630, "草图补全实验     ·     设计候选", 30, "msyh", SOFT, "rm")
    label(92, 2168, "晴 汐", 129, "msyhbd", "#fff5da")
    label(471, 2120, "Q I N G X I     /     0 1", 39, "georgia", "#f7ca93")
    label(471, 2208, "风捎来的信", 55, "msyh", "#fffae9")
    label(1393, 2208, "A Letter on the Wind", 43, "georgiai", "#ffe2bc", "rm")
    rule(93, 2311, 1392, "#797889")
    label(93, 2375, "正面实采色", 32, "msyh", "#f7ca93")
    label(1391, 2376, "SAMPLED SWATCHES    /    sRGB", 28, "georgia", "#e1decd", "rm")
    colors = swatches(art(e, "front"))
    for i, ((name, s), label0) in enumerate(
        zip(
            colors.items(),
            ("发", "肤", "瞳", "夹", "缎带", "上衣", "领", "裙", "袜", "鞋"),
            strict=True,
        )
    ):
        x = 153 + i * 131
        d.ellipse((x - 40, 2440, x + 40, 2520), fill=s["hex"])
        label(x, 2563, label0, 27, "msyh", "#fff3e1", "mm")
        label(x, 2610, s["hex"][1:].upper(), 21, "georgia", "#dcddeb", "mm")
    im = project(out, "sheet", buffers)
    im.thumbnail((2048, 1280), Image.Resampling.LANCZOS)
    im.convert("RGB").save(out / "overview.jpg", quality=96, subsampling=0)
    return colors


def build(motion):
    f = evidence(motion, "02d-motion")
    e = evidence(read(f / "motion.json")["views"], "02d-views")
    out = new_run("02d-sheet")
    print("Drawing", out.name, flush=True)
    samples = panel(e, f, out)
    print("Samples", samples, flush=True)
    result = interchange(out, out / "sheet.ora", "sheet")
    save(
        out / "sheet.json",
        dict(motion=motion, palette=samples, native=result, script=digest(__file__)),
    )
    seal(out)
    print("VERIFIED", out.name, verify(out))
    return out


if __name__ == "__main__":
    a = argparse.ArgumentParser()
    a.add_argument("--motion", required=True)
    build(**vars(a.parse_args()))
