"""Offline-only review builder. Paths in the interactive page and the static
contact sheet are checked against the sealed experiment tree before shipping.
"""

from pathlib import Path
import json
import shutil
from urllib.parse import quote, unquote

from PIL import Image

from .session import WORK, check, save, digest, scoped
from .evidence import artifact

WEB = Path(__file__).with_name("web")
EXT = {".png", ".jpg", ".jpeg", ".webp"}


def path(k):
    p = Path(k)
    if not p.is_absolute():
        p = scoped(WORK, p)
    check(p.is_file() and p.resolve().is_relative_to(WORK.resolve()), "Missing or out of bounds " + str(p))
    return p.relative_to(WORK).as_posix()


def href(k):
    return quote(path(k), safe="._/-")


def refs(files):
    return {k: href(v) for k, v in files.items() if v is not None}


def reveal(*blocks):
    return [dict(v, after=True) for v in blocks]


def hidden(*blocks):
    return [dict(v, before=True) for v in blocks]


def strip(text):
    return dict(type="text", style="strip", text=text)


def text(value):
    return dict(type="text", text=value)


def head(title, description=""):
    return dict(type="heading", title=title, text=description)


def call(title, description, warn=False):
    return dict(type="callout", title=title, text=description, warn=warn)


def note(*items):
    return dict(type="stack", items=list(items))


def listing(*lines):
    return dict(type="list", items=lines)


def files(items):
    return dict(type="files", files=refs(items))


def stats(*args):
    return dict(type="stats", rows=args)


def detail(label, *items, expand=False):
    return dict(type="detail", name=label, title=label, items=items, open=expand)


def section(slug, code, title, intro, *items):
    return dict(id=slug, kicker=code, title=title, intro=intro, items=items)


def pair(*items, spread=False):
    return dict(type="spread" if spread else "duo", items=items)


def card(
    src,
    title,
    *,
    code="",
    blind="",
    tag="",
    tone="",
    review="",
    caption="",
    links=None,
    views=None,
    ratio=None,
    baseline=None,
):
    c = dict(
        src=href(src), title=title, code=code, blind=blind, tag=tag, tone=tone, note=review, caption=caption
    )
    if links:
        c["files"] = refs(links)
    if views:
        c["views"] = refs(views)
    if baseline:
        pairs = baseline if isinstance(baseline, dict) else {"成稿": baseline}
        c["baselines"] = refs(pairs)
        for mode, v in pairs.items():
            item = src if mode == "成稿" else views[mode]
            with Image.open(WORK / path(v)) as one, Image.open(WORK / path(item)) as two:
                check(one.size == two.size, "Misaligned flash comparison")
    if ratio:
        c["ratio"] = str(ratio)
    return c


def grid(name, cards, n=3, *, resize=True, eager=False):
    return dict(type="plate", name=name, cards=cards, cols=n, resize=resize, eager=eager)


def big(src, title, **kwargs):
    return dict(type="big", card=card(src, title, **kwargs))


def link(value, dest):
    return dict(title=value, url=href(dest))


def table(cols, rows):
    check(all(len(row) == len(cols) for row in rows), "Table width")
    return dict(type="table", cols=cols, rows=rows)


def slider(left, right, a, b):
    first = path(a)
    second = path(b)
    with Image.open(WORK / first) as one, Image.open(WORK / second) as two:
        check(one.size == two.size, "Unmatched slider sizes")
    return dict(type="compare", left=left, right=right, a=href(first), b=href(second))


def sec(t):
    return f"{t:.2f} 秒"


def mm(t):
    m, s = divmod(round(t), 60)
    return f"{m} 分 {s:02} 秒"


def duration(t):
    h, m = divmod(round(t / 60), 60)
    return f"{h} 小时 {m:02} 分" if h else mm(t)


def pct(f):
    return f"{100 * f:.1f}%"


def image_folder(key):
    return artifact(key).parents[1]


def raw(key):
    return artifact(key)


def copy_reference(url):
    return refs({"原件": url})


def by_tag(keys):
    return sorted(keys.items(), key=lambda item: item[1]["label"])


def data_paths(obj):
    if isinstance(obj, (tuple, list)):
        for i in obj:
            yield from data_paths(i)
    if isinstance(obj, dict):
        for k, v in obj.items():
            if k in ("src", "a", "b", "url"):
                yield v
            elif k in ("files", "views", "baselines"):
                yield from v.values()
            else:
                yield from data_paths(v)


def save_bundle(report, final=False):
    d = WORK / "review"
    d.mkdir(exist_ok=True)
    sizes = {}
    for p in sorted(set(data_paths(report))):
        item = scoped(WORK, unquote(p))
        check(item.is_file(), "Broken data link " + str(p))
        if item.suffix.lower() in EXT:
            with Image.open(item) as image:
                sizes[p] = image.size
    report = dict(report, sizes=sizes)
    payload = json.dumps(report, ensure_ascii=False, allow_nan=False, separators=(",", ":")).replace(
        "<", r"\u003c"
    )
    markup = (WEB / "index.html").read_text(encoding="utf8")
    check(markup.count("__REPORT_DATA__") == 1, "Incorrect page template")
    backup = WORK / "development/gallery-versions"
    if (WORK / "index.html").exists():
        tag = digest(WORK / "index.html")[:12]
        out = backup / tag
        if not out.exists():
            out.mkdir(parents=True)
            for item in [
                WORK / "index.html",
                WORK / "catalog.html",
                d / "paper.css",
                d / "atelier.js",
                d / "catalog.js",
            ]:
                if item.exists():
                    shutil.copyfile(item, out / item.name)
    for name in ("paper.css", "atelier.js"):
        shutil.copyfile(WEB / name, d / name)
    (WORK / "index.html").write_text(
        markup.replace("__REPORT_DATA__", payload), encoding="utf8", newline="\n"
    )
    if final:
        save(d / "contents.json", report)
    print("page", len(payload), "characters", len(set(data_paths(report))), "linked files")


SECTIONS = [
    ("portraits", "晴汐正脸成图"),
    ("donors", "补绘定位"),
    ("flat", "原墨平涂与分区"),
    ("value", "同角度模型原稿与明暗"),
    ("fullcanvas", "补全透明边缘后的分层稿"),
    ("transfer", "晴汐续画"),
    ("composites", "桃子的两道题"),
    ("library", "原画分层与定位"),
    ("replay", "重放"),
    ("continuity", "跨部件与冲突检查"),
    ("held", "封存后查阅的参考"),
    ("scene", "书签原始工程"),
    ("scene-results", "夹书签对照"),
    ("maquettes", "比例与支撑"),
    ("extra-original", "补充 · 原角度与衣料"),
    ("extra-tilt", "补充 · 斜脸表情"),
    ("extra-tilt-tests", "补充 · 斜脸的重载与拒绝测试"),
    ("extra-proportion", "补充 · 正脸扶正、发卡与脸型"),
    ("extra-expressions", "补充 · 眼睑与嘴型试画"),
    ("extra-first", "补充 · 提醒前的九张正脸"),
    ("extra-revised", "补充 · 提醒后的九张正脸"),
    ("extra-colour", "补充 · 虹膜与衣料取色"),
    ("extra-cues", "补充 · 桃子眼神练习"),
    ("extra-prop", "补充 · 书签与松手"),
    ("exploration", "补充 · 其他试验"),
    ("a2-control", "正脸同种子比较"),
    ("history-coverage", "历史参考的改动范围"),
    ("review-boards", "匿名读图对照"),
    ("intermission", "中途审阅样稿"),
    ("registration-preview.png", "配准预览"),
    ("ink-review", "可见线条检查"),
    ("eye-review", "眼神运动检查"),
    ("counterexamples", "故障与恢复"),
    ("first-hour", "首小时记录"),
    ("development", "开发过程与失败样本"),
    ("edits", "早期动作草案"),
    ("edits-v3", "冻结的动作引导"),
    ("registration", "配准与可见笔迹"),
    ("guides", "实际引导图与蒙版"),
    ("attempts", "每次原始输入、采样与编解码对照"),
    ("anon", "打乱顺序的匿名画板"),
    ("review-cache", "中间预览"),
    ("recipes", "固定配方与探针"),
    ("frozen", "输入副本"),
    ("review", "报告附图"),
]


def catalog():
    """Render the index separately because its thumbnails are never trial inputs."""
    from .atlas import publish

    return publish()
