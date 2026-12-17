"""Can a particular drafting decision reach MOSS through these box nodes?

All cases are analytical controls. The optional CPU run submits previews only.
"""

import json
import time
from hashlib import sha256
from pathlib import Path
from PIL import ImageChops

from .stage import sample, object_boxes
from .desk import layout_workflow, mattes, layers
from .canvas import render
from .geometry import audit, projected
from .common import read, save, new_run, digest, verify, seal
from .prompting import expected_layout
from .native_layout import preview, windows_free
from .baseline import server, difference


def canonical(data):
    return sha256(
        json.dumps(
            data,
            sort_keys=True,
            ensure_ascii=False,
            separators=(",", ":"),
            allow_nan=False,
        ).encode()
    ).hexdigest()


def examples():
    for name, title, field, values, labels, explain in [
        (
            "punch",
            "圆孔的位置",
            "hole.x",
            [10, 34],
            ["离左边 10 mm", "离左边 34 mm"],
            "孔心平移了 24 mm。外轮廓没有变，文字只说孔靠近上端。左右偏心这个设计决定没有进入提示。",
        ),
        (
            "radius",
            "圆孔的直径",
            "hole.r",
            [3, 7],
            ["直径 6 mm", "直径 14 mm"],
            "直径变化超过一倍，布局仍只描述一个小孔。纸签若是有固定版型的道具，孔位与孔径需要独立的形状约束。",
        ),
        (
            "tilt",
            "纸签的倾斜方向",
            "bookmark.angle",
            [-10, 10],
            ["旋转 −10°", "旋转 +10°"],
            "在正俯视镜头下，两个相反角度的物件可以共享同一个外接矩形。两个角度都在本题允许的 12° 偏差内。",
        ),
        (
            "spine",
            "书的朝向",
            "book.angle",
            [-7, 7],
            ["旋转 −7°", "旋转 +7°"],
            "同样是正俯视。书脊和书角都换了方向，外接矩形仍然相同。仅凭矩形，无法唯一确定阅读方向。",
        ),
        (
            "round",
            "不到一个网格的位置变化",
            "bookmark.cx",
            [372.5, 373.0],
            ["中心 372.5 mm", "中心 373 mm"],
            "在 1536 × 1024 的宽画幅上，签框横向移动了一个像素。千分网格换算后，两次送到文本编码器的布局相同。",
        ),
        (
            "mirror",
            "左右镜像对照",
            "side",
            ["right", "left"],
            ["右侧", "左侧"],
            "两框同时镜像，整体和物件描述逐字相同。现在布局中的横坐标发生变化。它证明输入有区别，左右是否画对另看真实样本。",
        ),
    ]:
        inputs = []
        for value in values:
            s = sample()
            if field.startswith("hole."):
                s["bookmark"]["hole"][field.split(".")[1]] = value
            elif field.endswith(".angle"):
                s["camera"]["tilt"] = 0
                s[field.split(".")[0]]["angle"] = value
            elif field == "side":
                s = sample(value)
            else:
                s["canvas"] = [1536, 1024]
                s["bookmark"]["cx"] = value
            inputs.append(s)
        yield dict(key=name, title=title, labels=labels, explain=explain, scenes=inputs)


def card(scene, folder, index, call):
    if not audit(scene)["ok"]:
        raise ValueError("Only valid examples should be compared")
    graph = layout_workflow(scene)
    prefix = f"sample_{index:02d}"
    save(folder / (prefix + ".scene.json"), scene)
    save(folder / (prefix + ".api.json"), graph)
    expected = expected_layout(scene)
    if call:
        result = preview(call, folder, index, scene)
        if not result["matched"]:
            raise ValueError("Native output differs from calculation")
        expected = read(folder / f"layout_{index:03d}.result.json")["native"]
    else:
        result = None
    art = render(tuple(scene["canvas"]), layers(scene))
    art.save(folder / (prefix + ".png"))
    return dict(
        prefix=prefix,
        canvas=scene["canvas"],
        screen=object_boxes(scene),
        coords=projected(scene),
        text=expected,
        native_job=result["job"] if result else None,
        api_sha256=canonical(graph),
        layout_sha256=canonical(expected),
    ), art


def analyse(example, folder, index, call):
    (a, first), (b, second) = [
        card(scene, folder, index * 2 + k, call)
        for k, scene in enumerate(example["scenes"])
    ]
    screen = a["screen"] == b["screen"]
    same_graph = a["api_sha256"] == b["api_sha256"]
    same_layout = a["text"] == b["text"]
    delta = difference(first, second)
    before, after = (mattes(s) for s in example["scenes"])
    areas = {
        k: ImageChops.difference(before[k], after[k]).histogram()[255]
        for k in ("book", "bookmark", "hole")
    }
    name = example["key"]
    if (
        not delta["changed"]
        or same_graph != (name not in ("round", "mirror"))
        or same_graph != screen
        or same_layout != (name != "mirror")
    ):
        raise ValueError("Recheck the counterexample: " + name)
    return dict(
        **example,
        parts=[a, b],
        identical_boxes=screen,
        identical_api=same_graph,
        identical_layout=same_layout,
        changed_mask_pixels=areas,
        flat_pixels=delta,
    )


def execute(args):
    if args.native and min(windows_free()) < 3400:
        raise RuntimeError("Not enough free memory for CPU preview")
    folder = new_run("02-signal")
    print(folder, flush=True)
    start = time.monotonic()
    cases = []
    meta = dict(
        scope="Designer inputs and native caption. No sampler.",
        cases=cases,
        generated_pictures=0,
        network_requests_external=0,
        script_sha256=digest(Path(__file__)),
        native=args.native,
    )
    if args.native:
        (folder / "input").mkdir()
        with server(folder) as (call, stats):
            meta["comfy"] = stats["comfyui_version"]
            for i, s in enumerate(examples()):
                if min(windows_free()) < 1400 or time.monotonic() - start > 150:
                    raise RuntimeError("Time or system memory limit")
                cases.append(analyse(s, folder, i, call))
    else:
        for i, s in enumerate(examples()):
            cases.append(analyse(s, folder, i, None))
    meta.update(
        total_s=round(time.monotonic() - start, 3),
        same_api=sum(i["identical_api"] for i in cases),
        same_caption=sum(i["identical_layout"] for i in cases),
    )
    save(folder / "transfer.json", meta)
    from .comparison import render_page

    render_page(folder, "signal.html", "index.html", meta)
    seal(folder)
    verify(folder)
    print(
        folder / "index.html", meta["same_api"], meta["same_caption"], meta["total_s"]
    )


def options(commands):
    p = commands.add_parser("layout-transfer")
    p.add_argument("--native", action="store_true")
    p.set_defaults(run=execute)
