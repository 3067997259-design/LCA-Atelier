"""Portable work print. The ZIP contains no history, attempt ledger or absolute paths."""

import argparse
from pathlib import Path
from zipfile import ZipFile, ZIP_DEFLATED
import shutil
import time


from ..common import verify
from ..canvas import read_ora
from .blind import reveal
from .mixer import GAZE, LIPS, EYES, MOUTHS, actions
from .colour_book import swatch
from .parts_player import Project, pixels
from .session import WORK, utc, check, read, save, digest, scoped, seal

COLOURS = WORK / "exploration/colours-01"
TILT = WORK / "exploration/tilt-12"
SHELF = WORK / "exports"


def base(path):
    size, groups = read_ora(path)
    groups = list(reversed(groups))
    public = read(path.with_suffix(".ora.json"))
    check(public["file_sha256"] == digest(path), "Unexpected work print")
    return dict(
        size=list(size),
        layers=[q.name for q in groups],
        open=[q.name for q in groups if q.visible],
        sha256=digest(path),
        default_rgba=public["rgba_sha256"],
    )


def front(path):
    eyes = {k: list(v) for k, v in zip(GAZE, EYES, strict=True)}
    lips = {k or "original": list(v) for k, v in zip(LIPS, MOUTHS, strict=True)}
    lips = {k.removeprefix("lip "): v for k, v in lips.items()}
    pigments = {"iris": {k: [swatch(v)] if swatch(v) else [] for k, v in eyes.items()}}
    pigments.update({k: {"*": ["wash " + k]} for k in ("hair", "bow", "collar")})
    cues = {k: [list(eyes)[a[0]], list(lips)[a[1]]] for k, a in actions().items()}
    return dict(
        **base(path),
        base=["parent"],
        eyes=eyes,
        mouths=lips,
        cues=cues,
        pigments=pigments,
        wash=["iris"],
        start="listen",
    )


def tilted(path):
    eyes = {"look": [], "down": ["down"], "blink": ["blink"], "smile": ["smile"]}
    lips = {"original": [], "slight": ["slight"], "voice": ["voice"]}
    r = read(TILT / "run.json")["parameters"]["cues"]
    forms = {tuple(a + b): [e, m] for e, a in eyes.items() for m, b in lips.items()}
    cues = {k: forms[tuple(v["controls"])] for k, v in r.items()}
    return dict(
        **base(path),
        base=["original"],
        eyes=eyes,
        mouths=lips,
        cues=cues,
        pigments={},
        wash=[],
        start="look",
    )


def gather():
    files = {"S": TILT / "performance.ora"}
    specifications = {"S": tilted(files["S"])}
    names = sorted((v["label"], k) for k, v in reveal("A2").items())
    for key, code in names:
        files[key] = COLOURS / code / "colours.ora"
        specifications[key] = front(files[key])
    return files, specifications


def guide():
    return """# 晴汐　单机试用包

这是一次开发试验留下的候选工程。S 是原斜脸。AH01 至 AH09 是经过脸型和眼距修订的九张候选。AH03 是正式入选续画的直接稿，AH09 是修订时选作示例的另一张稿。它们都未获作者采用。

解压后，plates 中的 ORA 可在支持 OpenRaster 的绘图软件中查看。想看同一张脸的不同眼神，可用本包的 play.py。脚本需要 Python 3.10 或更高版本及 Pillow，离线使用，无需画室仓库、模型或显卡。请在解压后的目录运行，输出文件写在包外，已有文件不会被覆盖。

~~~sh
python play.py AH09 --list
python play.py AH09 listen --out ../listen.png
python play.py AH09 warm --out ../warm.png
python play.py AH03 down --wash iris,hair,bow,collar --out ../page.png
python play.py AH09 --eyes last --mouth smile --out ../end-of-line.png
python play.py AH09 listen --wash none --out ../source.png
python play.py S warm --out ../tilt.png
~~~

正脸默认只叠加虹膜取色。可用 --wash none 关闭，或从 iris、hair、bow、collar 中用半角逗号选取。后三项仍会漏掉发梢和部分衣领。S 沿用原色，不支持这些选项。正脸可选状态如下。

- listen 在听，first 看向页首，down 垂眼，last 看到页尾
- blink 眨眼，air 换气，relief 松一口气，rest 安静微笑
- warm 闭眼笑，small_smile 浅笑，reply 应声，reading_smile 读着笑
- 自由组合时每次指定一个眼神和一个嘴型。命令行使用 --eyes 和 --mouth 时省略命名状态

通过 sheet.json 核对每张底稿的 SHA-256，只读图层，跳过预览。原斜脸和九个正脸各有自己的坐标与部件，不能跨图搬用。闭眼自动撤下虹膜色层，表情变换总从干净底稿重组。在绘图软件中直接开关层时需自行遵守这个顺序。若修改了自己的副本，旧校验值就会失效。

本包不含手工点清单或训练数据。分层上色工程依赖先前开发标注，正脸修订曾收到一次作者提醒。重放成功只能说明部件可组合，不能证明故事表演正确或可以换镜头。
"""


def emit(name):
    start = time.monotonic()
    dest = scoped(SHELF, name)
    dest.mkdir(parents=True)
    verify(COLOURS)
    verify(TILT)
    script = Path(__file__).with_name("parts_player.py")
    files, specs = gather()
    pack = dest / "qingxi.zip"
    manifest = dict(format="QX-parts/1", plates=specs)
    save(dest / "sheet.json", manifest)
    (dest / "README.md").write_text(guide(), encoding="utf8")
    shutil.copyfile(__file__, dest / "export.py")
    with ZipFile(pack, "x", compression=ZIP_DEFLATED, compresslevel=3) as z:
        z.write(script, "play.py")
        z.write(dest / "sheet.json", "sheet.json")
        z.write(dest / "README.md", "README.md")
        for alias, item in files.items():
            z.write(item, f"plates/{alias}.ora")
    with ZipFile(pack) as z:
        check(z.testzip() is None and len(z.namelist()) == len(files) + 3, "Invalid package")
        for alias, spec in specs.items():
            p = Project(z.read(f"plates/{alias}.ora"), spec)
            check(pixels(p.pose()) == spec["default_rgba"], "Default frame differs")
    save(
        dest / "build.json",
        dict(
            at=utc(),
            package=digest(pack),
            size=pack.stat().st_size,
            actors=len(files),
            player=digest(script),
            source_colour=digest(COLOURS / "SHA256.json"),
            source_tilt=digest(TILT / "SHA256.json"),
            elapsed=time.monotonic() - start,
        ),
    )
    seal(dest)
    print(pack.name, pack.stat().st_size, len(files))


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("name")
    args = parser.parse_args()
    emit(args.name)
