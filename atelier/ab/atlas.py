"""Local contact sheet for the complete raster and OpenRaster evidence.

One static card per image, paired with the ORA of the same stem when present.
No script is necessary. The optional filter only changes which cards are visible.
"""

from collections import defaultdict
from html import escape
import shutil
from urllib.parse import quote

from PIL import Image

from .display import WEB, EXT, SECTIONS
from .blind import reveal
from .plates import thumbnail
from .session import WORK, check, digest

SKIP = (
    "review/thumb",
    "development/gallery-versions",
    "page-tests",
    "rehearsal/verify-01",
    "showcase/verification-01",
    "intermission/test-five-01",
)

EXTRAS = {
    "original": ("cloth-", "matte-", "glaze-", "wash-", "pockets-"),
    "tilt-tests": ("tilt-test-",),
    "tilt": ("tilt-",),
    "proportion": ("sight-", "roll-", "trim-", "jaw-", "cheeks-", "eye-room-", "forehead-", "socket-"),
    "expressions": ("act-", "doze-", "fold-", "exhale-", "lip-", "lower-", "release-", "speech-", "page-"),
    "first": ("second-take",),
    "revised": ("cast-",),
    "colour": ("bands-", "pigments-", "colours-"),
    "cues": ("split-", "inlay-", "cpu-", "edge-", "apertures"),
    "prop": ("insert-", "grip-"),
}


def group(relative):
    top, *parts = relative.parts
    if top == "exploration" and parts:
        for suffix, patterns in EXTRAS.items():
            if parts[0].startswith(patterns):
                return "extra-" + suffix
    return top


def entries(root):
    paths = []
    root = root.resolve()
    for p in root.rglob("*"):
        if p.suffix.lower() not in (EXT | {".ora"}) or not p.is_file():
            continue
        item = p.relative_to(root)
        if not any(item.is_relative_to(d) for d in SKIP):
            check(p.resolve().is_relative_to(root), "Nonlocal file")
            paths.append(item)
    return sorted(paths)


def escape_path(rel):
    return quote(rel.as_posix(), safe="._/-")


def thumbnails(rel, local):
    fn = WORK / rel
    sm = local / (digest(fn)[:24] + ".png")
    if not sm.exists():
        with Image.open(fn) as img:
            thumbnail(img, 260).save(sm)
    return escape_path(sm.relative_to(WORK))


def tile(rel, layered, tags, local):
    name = rel.as_posix()
    key = " ".join(label for token, label in tags.items() if token in name)
    img = thumbnails(rel, local)
    original = escape_path(rel)
    caption = escape(name)
    art = ""
    if layered:
        art = '<a href="' + escape_path(rel.with_suffix(".ora")) + '">分层 ORA</a>'
    return (
        f'<figure class="plate" data-key="{escape(key)}" data-layer="{int(layered)}">'
        f'<a class="frame" target="_blank" rel="noopener" href="{original}">'
        f'<img loading="lazy" decoding="async" src="{img}" alt="{caption}"></a>'
        f'<figcaption><span>{caption}</span><div class="files">'
        f'<a href="{original}">原图</a>{art}<small>{escape(key)}</small></div></figcaption></figure>'
    )


def publish():
    files = entries(WORK)
    tags = {
        key: v["label"]
        for part in ("A2", "glance", "think", "eyes", "relief")
        for key, v in reveal(part).items()
        if "/" not in key
    }
    local = WORK / "review/thumb"
    local.mkdir(exist_ok=True, parents=True)
    dirs = defaultdict(list)
    with_ora = {p.with_suffix(".png") for p in files if p.suffix.lower() == ".ora"}
    check(with_ora.issubset(set(files)), "Missing ORA preview")
    n = len(files) - len(with_ora)
    for p in files:
        if p.suffix.lower() != ".ora":
            dirs[group(p)].append(p)
    order = [(k, title) for k, title in SECTIONS if k in dirs]
    order.extend((k, k) for k in sorted(set(dirs) - {q[0] for q in order}))
    output = [
        '<!doctype html><html lang="zh-CN"><head><meta charset="utf-8">',
        '<meta name="viewport" content="width=device-width,initial-scale=1">',
        """<meta http-equiv="Content-Security-Policy" content="default-src 'none'; img-src 'self' file:; style-src 'self' file:; script-src 'self' file:; base-uri 'none'">""",
        '<title>全部图稿与分层工程 · 画室</title><link rel="stylesheet" href="review/paper.css"></head>',
        '<body id="top"><main class="catalog"><a href="index.html">← 回到画廊</a>',
        '<p class="eyebrow">LCA ATELIER &nbsp; / &nbsp; 01 &nbsp; / &nbsp; ARCHIVE</p>',
        "<h1>图稿、分层与失败记录</h1>",
        f'<p class="sub">共 {n:,} 份图片、{len(with_ora):,} 份分层工程。点缩略图看原尺寸，点 ORA 取同名工程。'
        "这里显示文件名和做法，含中间稿、遮罩和重复副本。实际采样次数请看画廊的运行记录。</p>",
        '<div id="finder" hidden><label for="q">搜图</label>'
        '<input type="search" id="q" placeholder="AH09 warm、书签、grip-01" autocomplete="off">'
        '<label class="only"><input id="layered" type="checkbox">仅分层</label>'
        '<button id="clear" type="button">重置</button><output id="matches" aria-live="polite"></output>'
        '<a href="#top">目录 ↑</a></div>',
        '<div id="groups" class="files">',
    ]
    for i, (k, title) in enumerate(order):
        output.append(f'<a href="#group-{i}">{escape(title)} · <span>{len(dirs[k])}</span></a>')
    output.append('</div><p id="empty" hidden>没找到对应的文件。试试只搜编号或一个文件夹名。</p>')
    for i, (k, title) in enumerate(order):
        output.append(f'<section id="group-{i}"><h2>{escape(title)}</h2><div class="gallery">')
        for p in dirs[k]:
            output.append(tile(p, p in with_ora, tags, local))
        output.append('</div><a href="#top">回目录 ↑</a></section>')
    output.append('</main><script src="review/catalog.js"></script></body></html>')
    shutil.copyfile(WEB / "catalog.js", WORK / "review/catalog.js")
    (WORK / "catalog.html").write_text("\n".join(output), encoding="utf8", newline="\n")
    print("catalog", n, "rasters", len(with_ora), "ORA", len(order), "chapters")
    return n, len(with_ora)


if __name__ == "__main__":
    publish()
