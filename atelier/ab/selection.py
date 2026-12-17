"""An image-only local review copy. The accompanying notes start closed."""

from base64 import b64encode
from io import BytesIO
from hashlib import sha256
from html import escape

from PIL import Image

from .session import WORK, check, save, seal, utc

PICKS = [
    (
        "原角度上色",
        "matte-03/wash.png",
        "原稿里最先吸引你的是哪一处？哪几处边界还看不清？",
        "保留原来的斜脸和墨线，按深浅线索补色。眼神比早稿清楚，画面右边的手、衣袖和发束仍有粘连。",
    ),
    (
        "正面头肩",
        "cast-01/A2-Q1-2718/listen.png",
        "从上一张转过来，她的脸型、年纪感和神态还像同一个人吗？",
        "选了一张原先带倾斜的候选，校正倾斜和发卡后，按一次脸型反馈收窄眼距和两颊。原草图的犹豫感仍有损失。",
    ),
    (
        "同一张脸的另一刻",
        "cast-01/A2-Q1-2718/warm.png",
        "你读到了什么表情？眼睫和眼尾是否贴合这张脸？",
        "尝试让她闭眼笑。修改范围集中在眼睑、眉、颊和嘴。头发与下颌沿用上一张。这个动作比松一口气容易读。",
    ),
    (
        "窗边",
        "inlay-13/think-mid.png",
        "先看整张图，她像是在做什么？她在看哪里？",
        "这张以既有原画为底，只改眉眼。目标是视线向侧下方移，短暂停下来思考。目前也可能只读成在看电脑。",
    ),
    (
        "书页之间",
        "insert-01/three.png",
        "从左向右看，右手正在做什么？哪个瞬间最像在用力？",
        "同一构图中移动纸签和持签的手，让书页逐步遮住纸签。最后一格手指尚未松开。没有测试抽出动作。",
    ),
]

TEMPLATE = """<!doctype html><html lang="zh-CN"><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; img-src data:; style-src 'unsafe-inline'; base-uri 'none'; form-action 'none'">
<title>窗边与书页 · 五张工作稿</title>
<style>
*{box-sizing:border-box}html{scroll-padding-top:18px}body{margin:0;color:#273b3a;background:#f8f6f0;font:16px/1.8 "Microsoft YaHei","PingFang SC",sans-serif}main{max-width:1350px;margin:auto;padding:0 5vw}
header{padding-top:32px}header,section,footer{border-bottom:1px solid #d8dacd;padding-bottom:26px}
h1,h2{font-family:"Songti SC","SimSun",serif;line-height:1.35;letter-spacing:.04em;margin:8px 0}
h1{font-size:clamp(27px,4vw,46px)}h2{font-size:26px}small{font:600 14px/1.4 Consolas,monospace;color:#8d5341;letter-spacing:.12em}
nav{display:flex;gap:.4em 1.5em;flex-wrap:wrap}a{color:#215f59;text-underline-offset:5px;font-size:14px}
section{padding:30px 0 40px;display:grid;grid-template-columns:minmax(0,2fr) minmax(240px,1fr);align-items:start;gap:3vw}
.wide{display:block}.wide aside{max-width:660px;padding-top:16px}aside{padding-top:10px}
img{margin:auto;display:block;max-width:100%;height:auto;max-height:88vh;object-fit:contain}
figure{margin:0;overflow:auto;max-width:100%;background:#eeebe3;line-height:0}
label{display:block;cursor:zoom-in}input{position:absolute;width:1px;height:1px;opacity:0}
input:checked+figure img{max-height:none;max-width:none}input:checked+figure label{cursor:zoom-out}
input:focus-visible+figure{outline:3px solid #175552;outline-offset:-3px}
summary{cursor:pointer;color:#215f59;font-size:15px}details{padding:12px 0;color:#535e59;border-top:1px solid #d8dacd}
p{margin:12px 0 20px}footer{font-size:14px;padding-top:22px;color:#59645d}
@media(max-width:710px){section{display:block}body{font-size:15px}h2{font-size:23px}main{padding:0 4.5vw}img{max-height:77vh}header{padding-top:18px}}
@media print{section{display:block;break-inside:avoid;break-before:page}header{padding:0}nav,summary,footer{display:none}img{max-height:64vh}}
</style>
<main><header id="top"><small>ATELIER &nbsp; / &nbsp; 01 — 05</small>
<h1>窗边与书页</h1>
<p>五张工作稿。先看画，再展开创作说明。点画面可切换原尺寸。</p>
<nav>__NAV__</nav></header>
__CARDS__
<footer>均为后续探索稿。原角度上色、转正和表情是同一人物晴汐，窗边为桃子。写字抬眼和全身姿态本次没有入选。<br>
<a href="#top">返回目录 ↑</a></footer></main></html>"""


def embed(im):
    # Export just the visible content. No ComfyUI recipes, comments or local paths.
    picture = im.convert("RGBA")
    if picture.getextrema()[-1] == (255, 255):
        picture = picture.convert("RGB")
    picture.info.clear()
    data = BytesIO()
    picture.save(data, format="PNG")
    payload = data.getvalue()
    inverse = Image.open(BytesIO(payload))
    check(
        not inverse.info and im.convert("RGBA").tobytes() == inverse.convert("RGBA").tobytes(),
        "Re-export changed pixels or included metadata",
    )
    return b64encode(payload).decode("ascii"), sha256(payload).hexdigest()


def make(final=False):
    picks = list(PICKS)
    if final:
        title, _, prompt, _ = picks[1]
        picks[1] = (
            title,
            "colours-01/A2-Q1-2718/colours.png",
            prompt,
            "原候选带着倾斜，发卡形状含混。扶正并处理发卡，按一次作者反馈收窄眼距与两颊，再从斜脸稿取虹膜颜色。神态仍比原稿平静。",
        )
        picks[4] = (
            "书页之间",
            "grip-04/story.png",
            "从左向右看，灰色物件去了哪里？手指离开的瞬间自然吗？",
            "分层构图里的动作从送入纸签一直到松手。纸签在第二格停住。第三格食指仍显得方。单格能否讲清方向，尚未通过。",
        )
    out = WORK / ("showcase" if final else "intermission") / "five"
    out.mkdir(parents=True, exist_ok=False)
    nav = []
    blocks = []
    rows = []
    for i, (title, rel, q, note) in enumerate(picks, 1):
        src = WORK / "exploration" / rel
        im = Image.open(src)
        payload, digest = embed(im)
        rows.append(dict(index=i, source=rel, png_hash=digest, size=im.size))
        nav.append(f'<a href="#p{i}">0{i}　{escape(title)}</a>')
        cls = "wide" if im.width > im.height * 1.5 else ""
        blocks.append(f"""<section id="p{i}" class="{cls}">
        <div><input type="checkbox" id="z{i}" aria-label="查看图 0{i} 原尺寸">
        <figure><label for="z{i}"><img alt="工作稿 0{i}　{escape(title)}" width="{im.width}" height="{im.height}" src="data:image/png;base64,{payload}"></label></figure></div>
        <aside><small>0{i} / 05</small><h2>{escape(title)}</h2>
        <p>{escape(q)}</p><details><summary>查看创作说明</summary><p>{escape(note)}</p></details>
        <a href="#{"p" + str(i + 1) if i < 5 else "top"}">{"下一张 ↓" if i < 5 else "回到开头 ↑"}</a></aside></section>""")
    text = TEMPLATE.replace("__NAV__", "".join(nav)).replace("__CARDS__", "\n".join(blocks))
    check(
        "file:" not in text and "D:" not in text and "http" not in text.replace("http-equiv", ""),
        "Non-portable asset",
    )
    page = out / "five.html"
    page.write_text(text, encoding="utf8")
    save(out / "manifest.json", dict(at=utc(), sha=sha256(page.read_bytes()).hexdigest(), rows=rows))
    seal(out)
    print(page.name, page.stat().st_size)


if __name__ == "__main__":
    import sys

    make("--final" in sys.argv)
