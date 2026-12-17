"""Bundle five locally verified working copies with their exact exposure table."""

import argparse
import hashlib
import shutil
from zipfile import ZipFile, ZIP_STORED

from ..common import verify
from .session import WORK, scoped, check, save, seal, read, digest, utc

NATIVE = WORK / "native/studio-01"
COLOUR = WORK / "exploration/colours-01/A2-Q1-2718/project.json"
MONO = WORK / "exploration/cast-01/A2-Q1-2718/cast.json"

CUES = {
    "listen": "听着",
    "first": "看向页首",
    "down": "垂眼",
    "last": "看到页尾",
    "blink": "轻闭眼",
    "air": "换气",
    "relief": "松气",
    "rest": "闭目浅笑",
    "warm": "笑弯眼",
    "small_smile": "嘴角轻扬",
    "reply": "应声",
    "reading_smile": "读着笑",
}


def manual():
    steps = read(MONO)["steps"]
    layers = read(COLOUR)["selections"]
    check(CUES.keys() == steps.keys() == layers.keys(), "Different cues")
    rows = []
    for tag, title in CUES.items():
        row = layers[tag]
        check(row["gesture"] == steps[tag]["layers"], "Different gesture layers")
        a = ", ".join(row["gesture"]) or "无"
        b = row["pigment"] or "关闭全部 iris 层"
        rows.append(f"| {title} | {a} | {b} |")
    return "\n".join(
        [
            "# 窗边与书页　五份 Krita 工程",
            "",
            "先打开 five.html 看五张工作稿。工程可用 Krita 打开，建议另存副本。它们还未获采用。晴汐的正面样稿是 AH09，经过一次作者提醒后修订。以下数字对应五张图。",
            "",
            "## 01　原角度上色",
            "",
            "01-wash.kra 有 32 层。80 是原墨线，90 是默认隐藏的蓝线。关闭 80 可以看色块怎样接住轮廓。手和头发仍有交叠不清的地方。",
            "",
            "需要取回原笔迹时，另用 01-wash-exact.ora。经 Krita 存回 ORA 后，墨层与蓝线层部分完全透明的位置变了隐藏色值。可见画面相同，原始数据以随附的 ORA 为准。",
            "",
            "## 02 和 03　同一张脸的两个工程",
            "",
            "02-front.kra 是有单独眼色的版本。03-acting.kra 保留本来的眼色，默认打开都是听着的状态。要看第 03 张闭眼笑，在 03 中保留 parent，再同时打开下面「笑弯眼」一行列出的五层。",
            "",
            "每次从只开 parent 开始。第二列是两份工程都要打开的层。第三列只用于 02。所有没有列出的层都关闭，尤其注意旧虹膜、嘴型和衣料取色层。",
            "",
            "| 想看的动作 | 02 与 03 共同使用的层 | 02 再打开 |",
            "| --- | --- | --- |",
            *rows,
            "",
            "关掉 under lids 会露出旧眼睛。要回到最初状态，按「听着」一行操作。换动作始终从同一底稿重组，不叠加上一次的表情。",
            "",
            "## 04　桃子",
            "",
            "04-think.kra 只有两层。开关 requested edit 可看眼神变化。这张是思考试片，动作还不够明确。",
            "",
            "## 05　灰纸签",
            "",
            "05-release.kra 里，右手有 push、loose、open 三种位置。保留没有这些前缀的公共图层，按同一前缀同时打开五层。push 按住，loose 渐松，open 离开。三个前缀全部关闭，右手退出画面。初始状态是 open。",
            "",
            "这四个状态从书签已送入后开始。five.html 第一格的书签还没送到底，对应另附的 05-approach.ora。看全条时依次用这份早稿、push、open、三组全关。单帧仍容易读成抽出。",
            "",
            "## 核对方法",
            "",
            "本机对五份原工程分别做 ORA 转 KRA，再导出 ORA 和 PNG。100 层的顺序、名字、可见性、不透明度和非透明内容均保持。返回的 ORA 还另测两组各十二种面部状态和四种松手状态。随包的 SHA256.json 列出原始文件指纹。仅用于本地复盘，未接入游戏。",
            "",
        ]
    )


def make(tag):
    verify(NATIVE)
    result = read(NATIVE / "verified.json")
    tot = result["totals"]
    check(
        tot["layers"] == 100
        and tot["trials"] == 28
        and not any(tot[k] for k in ("nontransparent", "metadata_fail", "changed")),
        "Review native preservation",
    )
    check(
        all(
            all(row[k]["changed"] == 0 for k in ("application", "recomposed", "embedded"))
            for row in result["items"].values()
        ),
        "Native drift",
    )
    out = scoped(WORK / "native", tag)
    out.mkdir()
    paths = {k + ".kra": NATIVE / k / (k + ".kra") for k in result["items"]}
    paths.update(
        {
            "01-wash-exact.ora": WORK / "exploration/matte-03/wash.ora",
            "05-approach.ora": WORK / "scene/approach.ora",
            "five.html": WORK / "showcase/five/five.html",
            "README.md": out / "README.md",
        }
    )
    (out / "README.md").write_text(manual(), encoding="utf8", newline="\n")
    hashes = {key: digest(p) for key, p in sorted(paths.items())}
    save(out / "files.json", hashes)
    paths["SHA256.json"] = out / "files.json"
    dest = out / "Atelier-five.zip"
    with ZipFile(dest, "x", compression=ZIP_STORED) as z:
        for name, p in sorted(paths.items()):
            z.write(p, name)
    with ZipFile(dest) as z:
        check(z.testzip() is None and sorted(z.namelist()) == sorted(paths), "Invalid ZIP")
        for k, p in paths.items():
            check(hashlib.sha256(z.read(k)).hexdigest() == digest(p), "ZIP entry changed")
    save(
        out / "delivery.json",
        dict(
            at=utc(),
            sha256=digest(dest),
            bytes=dest.stat().st_size,
            read_back=len(paths),
            grid=digest(NATIVE / "verified.json"),
            manifest=digest(out / "files.json"),
        ),
    )
    shutil.copyfile(__file__, out / "builder.py")
    seal(out)
    print(dest, dest.stat().st_size)


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("group")
    make(p.parse_args().group)
