"""Package a read-only layer inspector from already saved trial files.

Each example is an unmodified OpenRaster file. Per-state checksums refer
to outputs saved in the experiment, not to re-renderings made by this script.
"""

import argparse
import base64
import json
import shutil
from pathlib import Path
from PIL import Image

from .session import WORK, check, source, read, save, digest, scoped, utc, seal
from .plates import pixel_sha

WEB = Path(__file__).parent / "web"
BASE = WORK / "layers"
CUES = dict(
    listen="听着",
    look="看着",
    first="页首",
    down="页中",
    last="页尾",
    blink="轻闭眼",
    air="换气",
    relief="松开眉头",
    rest="闭眼浅笑",
    warm="笑弯眼",
    reply="应声",
    reading_smile="读着笑",
    small_smile="浅笑",
    watch="垂眼",
    read="读出声",
    think="垂眼浅笑",
    quiet="闭目",
)

# The crop windows are viewer controls for inspection. Nothing here is a drawing input.
EXAMPLES = [
    (
        "wash",
        "晴汐 · 原画上色",
        "exploration/matte-03/wash",
        [105, 62, 390, 390],
        "关掉虹膜的两层细节，留意注视点。去掉光影以后，头发与双手的分界仍不清楚。",
    ),
    (
        "lock",
        "手与长发",
        "exploration/pockets-01/alternatives",
        [63, 343, 440, 400],
        "切换手指与长发相交时的两种解释。两种都沿用原墨，没有选定最终画法。",
    ),
    (
        "tilt",
        "斜脸表情",
        "exploration/tilt-12/performance",
        [99, 48, 392, 392],
        "只改眼口。垂眼和张口可以在同一画布上接起来。要检查眼尾，可以点局部。",
    ),
    (
        "ah09",
        "正脸 · AH09",
        "exploration/colours-01/A2-Q1-2718/colours",
        [296, 166, 510, 510],
        "这张是作者提醒后修过眼距和脸型的示例。选闭眼笑，虹膜取色层会随眼睑一起关闭。",
    ),
    (
        "desk",
        "桃子 · 拆分",
        "library/desk/parts",
        [680, 400, 300, 300],
        "这是写字原画里拆出的现有像素。单看片段可检查远眼如何被头发遮住。藏起某层会留下洞。",
    ),
    (
        "think",
        "桃子 · 思考",
        "exploration/inlay-13/think-mid",
        [700, 340, 300, 300],
        "在局部看虹膜移动，再切回整张看能否读出在思考。这是后来的局部试修，正式题没有通过。",
    ),
    (
        "book",
        "纸签与手",
        "exploration/grip-04/unpinch",
        [452, 54, 565, 565],
        "从压住到松开，右手分成五个部分，纸签留在原处。移除手用来检查遮挡。没有画抽出动作。",
    ),
    (
        "sit",
        "坐姿与支撑",
        "maquettes/sit",
        [22, 391, 700, 746],
        "这个坐姿草模用来检查接触关系。标出支撑可以看到座面、腿和脚的位置，人物造型仍然留空。",
    ),
]


def sha_pixels(p):
    with Image.open(p) as img:
        return pixel_sha(img)


def records():
    table = {}
    count = 0
    total = 0
    for item in sorted(WORK.rglob("*.ora")):
        meta = read(item.with_suffix(".ora.json"))
        key = digest(item)
        check(key == meta["file_sha256"], "ORA changed " + item.name)
        entry = dict(
            size=meta["size"],
            merged=meta["rgba_sha256"],
            layers=[[x["name"], x["box"], x["visible"], x["sha256"]] for x in meta["layers"]],
            length=item.stat().st_size,
        )
        if key in table:
            check(entry == table[key]["meta"], "Conflicting metadata for identical file")
        else:
            table[key] = dict(meta=entry, paths=[])
        table[key]["paths"].append(item.relative_to(WORK).as_posix())
        total += len(meta["layers"])
        count += 1
    return table, dict(
        archives=count,
        unique=len(table),
        layers=total,
        unique_default=len({x["meta"]["merged"] for x in table.values()}),
    )


def example(code, title, stem, window, comment, library):
    path = WORK / (stem + ".ora")
    meta = library[digest(path)]["meta"]
    w, h = meta["size"]
    x, y, a, b = window
    check(0 <= x < x + a <= w and 0 <= y < y + b <= h, "Crop bounds")
    source_dir = path.parent
    names = [row[0] for row in meta["layers"]]
    on = [row[0] for row in meta["layers"] if row[2]]
    states = []

    def add(label, visible, target):
        parts = list(visible)
        check(0 < len(parts) == len(set(parts)) and set(parts).issubset(names), "Outside this stack")
        seq = [i for i, n in enumerate(names) if n in parts]
        check(len(seq) == len(parts), "Nonunique layer names")
        states.append(dict(title=label, on=seq, hash=target))

    def saved(title, parts, file):
        add(title, parts, sha_pixels(source_dir / (file + ".png")))

    if code == "wash":
        add("上色稿", on, meta["merged"])
        saved("去瞳心细节", [v for v in on if v[:2] not in {"41", "42"}], "no-pupil")
        saved("去辅助线", [v for v in on if v[:2] not in {"53", "54", "56"}], "no-blue")
        saved("平涂与墨线", [v for v in on if int(v[:2]) < 20 or v.startswith("80")], "no-light")
        saved("只看分区", [v for v in on if int(v[:2]) < 20], "material")
    elif code == "lock":
        add("原上色", on, meta["merged"])
        saved("袖口在前", on + ["construction"], "construction")
        saved("发束在前", on + ["tress"], "tress")
    elif code in ("tilt", "ah09"):
        sheet = read(WORK / "exports/kit-01/sheet.json")["plates"]["S" if code == "tilt" else "AH09"]
        check(digest(path) == sheet["sha256"], "Wrong package source")
        for cue, (eye, mouth) in sheet["cues"].items():
            parts = sheet["base"] + sheet["eyes"][eye] + sheet["mouths"][mouth]
            if code == "tilt":
                saved(CUES[cue], parts, "cue-" + cue)
            else:
                named = read(source_dir / "project.json")["named"]
                add(CUES[cue], parts + sheet["pigments"]["iris"][eye], named[cue]["iris"])
        if code == "ah09":
            add("原眼色", sheet["base"], named["listen"]["source"])
            add("衣发也取色", on + ["wash hair", "wash collar", "wash bow"], named["listen"]["complete"])
    elif code == "desk":
        add("完整原画", on, sha_pixels(source("desk")))
    elif code == "think":
        add("局部试修", on, meta["merged"])
        add("原画", ["parent"], sha_pixels(source("front")))
    elif code == "book":
        for key, label in (("push", "压住"), ("loose", "松指"), ("open", "分开"), ("free", "移除右手")):
            parts = [n for n in names if " / " not in n or n.startswith(key + " / ")]
            saved(label, parts, key)
    elif code == "sit":
        add("坐姿", on, meta["merged"])
        saved("显示支撑", names, "sit-guide")
    active = next(i for i, s in enumerate(states) if [names[j] for j in s["on"]] == on)
    check(states[active]["hash"] == meta["merged"], "Default differs from recorded state")
    return dict(
        code=code,
        title=title,
        source=stem + ".ora",
        file=digest(path),
        window=window,
        comment=comment,
        states=states,
        active=active,
    )


def package(tag):
    library, info = records()
    examples = [example(*args, library) for args in EXAMPLES]
    info["states"] = sum(len(e["states"]) for e in examples)
    outgoing = scoped(BASE, tag)
    outgoing.mkdir(exist_ok=False, parents=True)
    facts = dict(index=library, examples=examples, count=info)
    save(outgoing / "index.json", facts)
    data = json.dumps(facts, ensure_ascii=False, separators=(",", ":")).replace("<", r"\u003c")
    payload = []
    for ex in examples:
        body = base64.b64encode((WORK / ex["source"]).read_bytes()).decode("ascii")
        payload.append(f'<script type="application/octet-stream" id="ora-{ex["code"]}">{body}</script>')
    page = (WEB / "layers.html").read_text(encoding="utf8")
    for key, value in [
        ("__STYLE__", (WEB / "layers.css").read_text(encoding="utf8")),
        ("__INDEX__", data),
        ("__FILES__", "\n".join(payload)),
        ("__READER__", (WEB / "read_stack.js").read_text(encoding="utf8")),
        ("__VIEW__", (WEB / "layers.js").read_text(encoding="utf8")),
    ]:
        check(page.count(key) == 1, "Template slot " + key)
        page = page.replace(key, value)
    result = outgoing / "layers.html"
    result.write_text(page, encoding="utf8", newline="\n")
    save(
        outgoing / "build.json",
        dict(
            when=utc(),
            digest=digest(result),
            size=result.stat().st_size,
            count=info,
            embedded=len(examples),
        ),
    )
    shutil.copyfile(__file__, outgoing / "builder.py")
    for src in ("layers.html", "layers.css", "read_stack.js", "layers.js"):
        shutil.copyfile(WEB / src, outgoing / ("source-" + src))
    seal(outgoing)
    print(result, info, result.stat().st_size)


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("name")
    package(ap.parse_args().name)
