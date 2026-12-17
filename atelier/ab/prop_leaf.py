"""Static insertion has two render treatments and an independent motion check."""

from .blind import reveal as answers
from .display import (
    big,
    by_tag,
    call,
    card,
    detail,
    files,
    grid,
    head,
    raw,
    reveal,
    section,
    slider,
    stats,
    table,
    text,
)
from .session import WORK, read, check


def sample(k, v):
    home = WORK / "scene-results" / k
    title = "保留握持区 · 局部补画" if "layers" in k else "整幅图生图"
    return card(
        home / "scene.png",
        title,
        code=v["label"],
        tone="bad",
        tag="方向不明",
        review=v["read"],
        links={"分层稿": home / "scene.ora", "核验": home / "report.json"},
        views={
            "原始解码": raw(k),
            "缩小看": home / "thumbnail.png",
            "差异": home / "change-x3.png",
            "同姿势换折痕": home / "fold-at-same-angle.png",
        },
        baseline={
            "成稿": "scene/proposal.png",
            "原始解码": "scene/proposal.png",
            "同姿势换折痕": home / "scene.png",
        },
    )


def opened():
    src = WORK / "exploration/grip-04"
    data = read(src / "report.json")
    faces = data["states"]
    rows = []
    for k, name in [("push", "仍捏住"), ("loose", "滑向边缘"), ("open", "已经放开"), ("free", "右手移出")]:
        v = faces[k]
        rows.append(
            [
                name,
                f"{v['grip']:,}",
                f"{v['exposed']:,}",
                str(v["hole_over_hand"]),
                str(v["hole_changed"]),
                str(v["unshadowed_hole_delta"]),
                str(v["outside"]),
            ]
        )
    return [
        head(
            "手离开以后，纸签要留在原处",
            "以下是冻结单帧评阅以后，从第三格分层工程接着做的松手测试。没有新增模型采样。",
        ),
        big(src / "story.png", "从靠近书页到右手移开，第二格起纸签保持不动"),
        text(
            "第一格取自夹入前段，第二格送到底，第三格松开，最后右手离开画面。手指和书签分离后，圆孔仍在原位，左手继续扶书。松手的第三格里，原本藏在纸签背面的指尖仍然偏方。"
        ),
        detail(
            "松手的中间格、失手稿与图层重开",
            big(src / "detail.png", "从捏稳开始。第二格手指仍有一点重叠，第三格完全离开"),
            table(
                [
                    "右手",
                    "夹持重叠 px",
                    "纸签露出 px",
                    "圆孔被手挡住 px",
                    "孔内颜色变化 px",
                    "关掉手影后的孔内变化 px",
                    "局部以外变化 px",
                ],
                rows,
            ),
            text(
                "书页、纸签前后段和左手保持同一图层。把右手向画面右上移，拇指和其余手指分别向两侧打开，再算两层手影。孔内还会看到桌面由暗变亮。去掉手影，孔内差异才回到零。重叠面积只描述这个视角，不代表真实握力。"
            ),
            big("exploration/grip-02/detail.png", "早期只转拇指，第三格掌根弯得过猛"),
            text(
                "首试在关节附近的变换检查中停止，已留下前两格。交付版将三组右手和投影交错放在纸签前后，回到空手时关闭它们。31 层工程来回切换六次，逐像素复现原帧。"
            ),
            files(
                {
                    "松手工程": src / "unpinch.ora",
                    "松手后": src / "free.png",
                    "图层和动作核对": src / "report.json",
                    "早稿检查中止": "exploration/grip-01/failure.json",
                    "仅旋转拇指的早稿": "exploration/grip-02/open.png",
                }
            ),
        ),
    ]


def prop():
    scene = WORK / "scene"
    root = WORK / "exploration/insert-01"
    screen = answers("insert")
    rows = []
    for k, v in by_tag(screen):
        r = read(WORK / "scene-results" / k / "report.json")
        rows.append(
            [
                v["label"],
                f"{r['hold_px']:,}",
                f"{r['raw_hold_diff']:,}",
                f"{r['hold_diff']:,}",
                f"{r['fold_automatically_visible_px']:,}",
            ]
        )
    control = read(root / "report.json")
    seq = []
    for i, r in enumerate(control["frames"], 1):
        seq.append(
            [
                str(i),
                f"{r['hole'][1]:.1f}",
                f"{r['pinch_y']:.1f}",
                f"{r['exposed']:,}",
                f"{r['pressure']:,}",
                str(r["contact_buried"]),
            ]
        )
    lookup = read(scene / "lookup.json")
    check(lookup["v1"] == lookup["d13_restored"] and not lookup["extraction_drawn"], "Version history")
    return section(
        "prop",
        "05    /    CONTINUITY",
        "那张灰纸签，进去了还是出来了",
        "只看手、纸签和书。灰签有圆孔，书脊下方另有一条细带。不要让故事里的文字替画面解释方向。",
        grid("inserted", [sample(k, v) for k, v in by_tag(screen)], 2),
        *reveal(
            call(
                "两张单帧都只读到「捏住了」",
                "同一张起稿，同一个种子 3141，去噪 0.65。两张里手和书页的关系都在，单看一张，夹入和抽出都有可能。I01 留住圆孔，指缝却断。I02 统一了光影，灰签偏棕，指根上方多出一片白。",
                True,
            ),
            detail(
                "同一构图，检查手指、纸签前后段和折痕变化",
                grid(
                    "insert-geometry",
                    [
                        card(
                            scene / "proposal.png", "自制起稿", links={"可编辑分层": scene / "proposal.ora"}
                        ),
                        card(scene / "locked.png", "局部组保护的接触区"),
                        card(scene / "alpha.png", "局部组的采样后合成权重"),
                    ],
                ),
                table(
                    ["稿件", "共同核对区 px", "解码后已变 px", "交稿后已变 px", "同构图换折痕后可见 px"],
                    rows,
                ),
                text(
                    "平面组依题可改整张。局部组原始解码仍改动了绝大多数接触区像素，是合成把接触处原封不动地放回去。平面组成图整层不透明，换下面的纸签看不到变化。要保留折痕可以再分离成图，但这次没有计入那份工作。"
                ),
                files(
                    {
                        "构图与接触": "scene/report.json",
                        "起稿步骤": "scene/book.py",
                        "交错位置": "scene/test.png",
                        "两张的原始判读": "decisions/insert/read.json",
                    }
                ),
            ),
        ),
        head("隐藏文字，再按顺序看一次"),
        big(root / "three.png", "关掉生成器，重开自制纸签的工程后分三步移动", blind="按从左到右的顺序看"),
        *reveal(
            text(
                "三格都是调取自制起稿的部件，保持左手、书页与纸签的各层关系。前两格逐像素复现了原来两个姿势，第三格把靠近圆孔的右手继续往下送。按顺序看比单帧清楚。最后手仍捏着纸签，松手和抽出都没有画进这组三格。"
            ),
            detail(
                "看手指靠近页缘时的遮挡",
                big(root / "grip.png", "局部 · 夹入过程中手指和孔的位置"),
                table(
                    [
                        "从左向右",
                        "圆孔 y",
                        "夹持中心 y",
                        "可见纸签 px",
                        "接触区域 px",
                        "埋进页内的手指接触 px",
                    ],
                    seq,
                ),
                text("坐标以画面顶边为零，向下增加。接触区是几何蒙版重叠，无法测出真实的握力。"),
                files(
                    {
                        "第一次接近": root / "frame-1.png",
                        "第二次送入": root / "frame-2.png",
                        "第三次送入": root / "frame-3.png",
                        "前一格工程": "scene/approach.ora",
                        "最后一格工程": root / "deeper.ora",
                        "三帧核对": root / "report.json",
                    }
                ),
            ),
            *opened(),
            head("过些天，再用一张有折痕的灰签"),
            grid(
                "later-day",
                [
                    card(scene / "personal-v1.png", "第 13 天 · 个人纸签 v1", ratio="96 / 454"),
                    card(scene / "personal-v2.png", "第 64 天 · 增加折痕 v2", ratio="96 / 454"),
                ],
                2,
            ),
            slider("原放置位置 · v1", "同一位置 · v2", scene / "proposal.png", scene / "fold.png"),
            stats(
                (f"{lookup['changed']:,}", "纸签原件有变化的像素"),
                ("3,143", "放入画面后变化的像素"),
                ("0", "纸签以外的变化"),
                ("0", "第 13 天恢复像素差"),
            ),
            text(
                "第 100 天只核验可调出有折痕的个人纸签，并能切回第 13 天的原始散列。相似的店内纸签不能替用。日期指故事节点，本次没有运行百日剧情，也没有另画抽出动作。"
            ),
            files(
                {
                    "折痕工程": "scene/fold.ora",
                    "版本关系": "scene/continuity.json",
                    "调取与复原": "scene/lookup.json",
                }
            ),
        ),
    )
