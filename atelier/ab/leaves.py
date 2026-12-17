"""Original-angle and body chapters of the offline review."""

import numpy as np
from PIL import Image

from .blind import reveal as answers
from .display import (
    section,
    grid,
    card,
    call,
    files,
    head,
    pair,
    detail,
    slider,
    big,
    stats,
    raw,
    table,
    text,
    reveal,
    pct,
    by_tag,
)
from .plates import changes
from .session import WORK, check, read, source


def maquette():
    root = WORK / "maquettes"
    data = read(root / "geometry.json")["studies"]
    options = []
    for i, key in enumerate(("h48down", "h48up", "h52down", "h52up")):
        info = data[key]
        options.append(
            card(
                root / (key + ".png"),
                "髋高 " + pct(info["hip_mean"]) + "　衣腰 " + pct(info["waist"]),
                code=f"M0{i + 1}",
                ratio="300 / 468",
                review="名义裙摆离地 " + pct(info["hem_nominal"]) + "。",
                links={"分层稿": root / (key + ".ora")},
                views={"骨架与基准线": root / (key + "-guide.png")},
            )
        )
    sit = data["sit"]

    def diff(a, b):
        return int(changes(*(Image.open(root / (k + ".png")) for k in [a, b])).sum())

    hips = [diff("h48" + k, "h52" + k) for k in ["down", "up"]]
    hems = [diff("h" + k + "down", "h" + k + "up") for k in ("48", "52")]
    return section(
        "body",
        "06    /    FORM",
        "同为 5.75 头身，哪里变长了",
        "四个轮廓用同一台相机、同样的头高、鞋底和桌椅。先只看腿长和身量。这里没有给晴汐定身材，也没有把无脸人偶算作立绘。",
        grid("ratio", options, 4),
        *reveal(
            call(
                "腰线和裙摆改变了第一眼的判断",
                "M01 换到 M02，髋和膝都没动，裙摆上提却让腿显得长了。M01 换到 M03，髋确实抬高了，裙下看见的变化很小。"
                "我会保留 M02 与 M04 作为下一轮并排的服装试样。它们仍需和脸、肩、手脚的量感一起看。",
            ),
            pair(
                slider("M01　髋低", "M03　只升髋", root / "h48down.png", root / "h52down.png"),
                slider("M01　衣腰低", "M02　只提衣腰和裙摆", root / "h48down.png", root / "h48up.png"),
            ),
            table(
                ["保持什么", "改动", "可见像素变化", "读图边界"],
                [
                    [
                        "同样的低衣腰 / 高衣腰",
                        "髋离地 48% → 52%",
                        f"{hips[0]:,} / {hips[1]:,}",
                        "膝盖约升高 2% 总身高",
                    ],
                    [
                        "同样的低髋 / 高髋",
                        "衣腰 58.7% → 62.7%",
                        f"{hems[0]:,} / {hems[1]:,}",
                        "固定裙长，裙摆随之上移",
                    ],
                ],
            ),
            text(
                "按画布上任意通道变化计数，包含边缘抗锯齿。面积只描述这张几何图改动了多少，不测量年龄感。头顶不计发饰。骨架图红线为髋，绿色为衣腰，棕线为估算的重心投影。"
            ),
        ),
        head("坐下以后，重量交给哪里"),
        pair(
            big(root / "sit.png", "侧面轮廓", blind="M05　坐姿"),
            big(root / "sit-guide.png", "髋、膝、踝和三处接触", blind="M05　支撑位置"),
        ),
        *reveal(
            stats(
                ("0", "座面间隙"),
                ("0", "手掌到书面的间隙"),
                (pct(sit["knee_clearance"]), "膝上到桌底净空 / 站高"),
                (pct(sit["seat_to_knee_x"]), "最近膝心越过椅面前沿 / 站高"),
            ),
            text(
                "单独使用髋高 50% 的侧面假人。躯干前倾 11°，肩、肘、腕由手掌落点反解，双脚落地。座面、书面和鞋底能接住身体，桌腿附近仍需换角度看深度。这里没验证肌肉受力、动态平衡、衣褶或角色表演。"
            ),
            files(
                {
                    "坐姿工程": root / "sit.ora",
                    "骨长与坐标": root / "geometry.json",
                    "五格总览": root / "row.png",
                    "计算过程": root / "source.py",
                }
            ),
        ),
    )


def a1card(k, v):
    if k == "flat":
        return card(
            WORK / "flat/flat.png",
            "原墨平涂",
            code=v["label"],
            tag="仅粗稿",
            review=v["read"],
            ratio="649 / 765",
            baseline=source("clean"),
            views={
                "去明暗": "flat/flat.png",
                "检查区域": "flat/unresolved.png",
                "原墨对位": "ink-review/flat.png",
            },
            links={
                "完整画布 ORA": "fullcanvas/flat/flat.ora",
                "重开核验": "fullcanvas/flat/fix.json",
                "初版 ORA": "flat/flat.ora",
            },
        )
    key, method = k.split("/")
    seed = key.split("-")[-1]
    ii = WORK / "value" / key
    common = {"模型原图": raw(key), "原墨对位": "ink-review/" + key + "-" + method + ".png"}
    if method == "direct":
        return card(
            ii / "raw-crop.png",
            "直接上色 · " + seed,
            code=v["label"],
            tag="未完成",
            tone="bad",
            review=v["read"],
            ratio="649 / 765",
            baseline=source("clean"),
            views=common,
            links={"模型原图": raw(key)},
        )
    return card(
        ii / "value.png",
        "转移明暗 · " + seed,
        code=v["label"],
        tag="仅粗稿",
        review=v["read"],
        ratio="649 / 765",
        baseline=source("clean"),
        views=dict(
            common, 去明暗="flat/flat.png", 检查区域=ii / "changed.png", 差异放大=ii / "difference-x7.png"
        ),
        links={
            "完整画布 ORA": WORK / "fullcanvas" / key / "value.ora",
            "重开核验": WORK / "fullcanvas" / key / "fix.json",
            "初版 ORA": ii / "value.ora",
            "转移位置": ii / "report.json",
        },
    )


def colour_numbers():
    rows = []
    control = np.array(Image.open(WORK / "flat/flat.png").convert("RGB"), np.int16)
    for seed in [1729, 2718]:
        d = WORK / "value" / f"A1-color-{seed}"
        ref = read(d / "report.json")
        delta = abs(np.asarray(Image.open(d / "value.png").convert("RGB")) - control).max(axis=2)
        moved = delta > 0
        check(ref["edited"] == int(moved.sum()), "Paint delta differs")
        rows.append(
            [
                str(seed),
                format(ref["edited"], ","),
                str(int(np.median(delta[moved]))),
                str(int(np.percentile(delta[moved], 95))),
                str(ref["outside"]),
            ]
        )
    return rows


def leak_table(q):
    row = []
    for t in [20, 48, 90, 128]:
        sample = [r for r in q["leakage"] if r["t"] == t]
        row.append(
            [
                str(t),
                *[(("漏出 " if k["touches_edge"] else "闭合 ") + format(k["area"], ",")) for k in sample],
            ]
        )
    return table(["透明度阈值", "只用墨线", "加蓝稿", "再加隐藏接缝"], row)


def late_tilt():
    """Supplementary tests, not counted as A2 or as the B migration."""
    root = WORK / "exploration"
    pocket = root / "pockets-01"
    now = root / "tilt-12"
    pr = read(pocket / "report.json")
    qa = read(root / "tilt-test-03-proof/summary.json")
    independent = read(root / "tilt-test-03/receipt.json")
    before = read(root / "tilt-test-01-proof/summary.json")
    check(pr["default_identical"] and qa["reference"] == now.name, "Tilted project mismatch")
    rows = qa["results"]
    cases = {
        "copy": "同稿副本",
        "padding": "画布加边",
        "small": "缩小到 80%",
        "large": "放大到 120%",
        "early": "早期分层版",
    }

    def diffs(info):
        return sum(info["exact_control"].values())

    check(diffs(rows["padding"]) == diffs(rows["copy"]) == 0, "Unstable crop")
    history = before["results"]["padding"]["exact_control"]
    poses = {
        "look": "底稿",
        "watch": "垂眼",
        "read": "垂眼说话",
        "blink": "自然闭眼",
        "warm": "闭眼笑",
        "reply": "睁眼应声",
        "think": "垂眼浅笑",
        "quiet": "抿嘴笑",
        "air": "呼气",
    }
    info = read(now / "run.json")["parameters"]

    def cue(k):
        entry = info["cues"][k]
        return card(
            now / f"cue-{k}.png",
            poses[k],
            ratio="649 / 765",
            baseline=now / "cue-look.png",
            review=f"比底稿改变 {entry['changed']:,} 个像素。",
        )

    return [
        detail(
            "看手掌与头发交叠的两种解释",
            big(pocket / "comparison.png", "上排是蓝稿与默认版，下排是两种不同的分法"),
            text(
                f"用五个深浅阈值和四种补缝半径寻找蓝稿里围住的区域。与已有分区相比，手与发有 {pr['potential_conflict']:,} 个像素值得重看。画面右侧的袖子在深色定线里几乎没有袖口，蓝稿却给出整块轮廓。两种分法各有代价。"
            ),
            grid(
                "pockets",
                [
                    card(pocket / "pencil.png", "原分区"),
                    card(pocket / "construction.png", "先按蓝稿闭合"),
                    card(pocket / "tress.png", "让部分发束压在前面"),
                ],
            ),
            files(
                {
                    "分区冲突": pocket / "risk.png",
                    "默认仍为原稿的分层文件": pocket / "alternatives.ora",
                    "20 次分区": pocket / "report.json",
                }
            ),
        ),
        head(
            "不转头，她能再说一句吗",
            "只给新进程一份已上色的分层文件。眼与嘴取自它已有的图层。这里没有把新表情当成新的角色样本。",
        ),
        grid("tilt-cues", [cue(k) for k in ("look", "watch", "warm")], 3),
        text(
            "垂眼时，两眼沿着画面下方看，眼皮沿各自的弧线落下。原先的歪头、腮红笔触、下颌和手都留在原处。远眼仍有一点硬，睫毛与侧发交界还会留下小黑点。"
        ),
        files(
            {
                "九格近看": now / "heads.png",
                "全幅九格": now / "story.png",
                "表演分层稿": now / "performance.ora",
                "眼睑与头发的分界": now / "links.png",
                "每次改动": now / "run.json",
            }
        ),
        detail(
            "另外六种组合与走偏的眼神",
            grid("tilt-others", [cue(k) for k in ("reply", "read", "think", "blink", "quiet", "air")], 3),
            grid(
                "tilt-read",
                [
                    card(root / "tilt-09/cue-watch.png", "下缘发方", ratio="649 / 765"),
                    card(
                        root / "tilt-10/cue-watch.png",
                        "上眼白太多",
                        ratio="649 / 765",
                        review="像是吓了一跳。",
                    ),
                    cue("watch"),
                ],
            ),
            text(
                "用原稿的虹膜颜料和高光分别取样，再沿原睫毛的弧线取笔触。低头时眼睑遮住一部分虹膜。早期稿瞳色溢出，后来又出现上下缘接近平行的方眼。"
            ),
            files(
                {
                    "漏色的早稿": root / "tilt-04/choices.png",
                    "第一次压低眼睑": root / "tilt-05/choices.png",
                    "惊讶的版本": root / "tilt-10/choices.png",
                    "当前眼睑对照": now / "choices.png",
                }
            ),
        ),
        detail(
            "换画布、缩放、缺图层，能否再打开",
            stats(
                (str(qa["tested_replays"]), "状态逐一重放"),
                (str(qa["incompatible"]), "损坏输入被拒绝"),
                (str(qa["new_identities"]), "新角色"),
            ),
            table(
                [
                    "输入",
                    "状态数",
                    "眼定位偏差 / 原像素",
                    "嘴定位偏差 / 原像素",
                    "裁回后变化",
                    "生成部件用时",
                ],
                [
                    [
                        cases[k],
                        str(v["replayed"]),
                        f"{v['eye_error']:.3f}",
                        f"{v['mouth_error']:.3f}",
                        str(diffs(v)) if k in ("copy", "padding") else "不同底图，不比较",
                        f"{independent['results'][k]['seconds']:.2f} 秒",
                    ]
                    for k, v in rows.items()
                ],
            ),
            text(
                f"最初只是加空白边，九个状态合计已有 {sum(history.values())} 处像素不同。眼心坐标延后取整以后，每个状态裁回原图均一致。缩放和旧版只核对定位与各自的重放，没有要求采样后的图等于原尺寸。"
            ),
            text(
                "删掉一只虹膜、抹去嘴的线索或去掉必要图层都会停下。每次在单独进程里重开，记录输入文件。颜色工程本身已经用过旧的标记点。这里只检验重用同一份工程的能力。"
            ),
            files(
                {
                    "最早的加边偏差": root / "tilt-test-01-proof/summary.json",
                    "输入与拒绝": root / "tilt-test-03/receipt.json",
                    "重开结果": root / "tilt-test-03-proof/summary.json",
                    "独立试验程序": root / "tilt-test-03/testing.py",
                }
            ),
        ),
    ]


def angle(edition="glaze-02", after=False):
    a = answers("A1")
    q = read(WORK / "flat/report.json")
    follow = WORK / "exploration" / edition
    review = read(follow / "wash.json")
    extra = card(
        follow / "wash.png",
        "另试 · 原线下重算色块",
        code="S01",
        ratio="649 / 765",
        tag="不计入主测",
        review="两眼能找到注视点。画面右手的指节和头发仍黏在一起，领结边界与袖褶也要再画。仅供比较。",
        baseline=source("clean"),
        links={"25 层工程": follow / "wash.ora", "原墨与瞳心记录": follow / "wash.json"},
        views={
            "去明暗": follow / "no-light.png",
            "去瞳心": follow / "no-pupil.png",
            "色块底": follow / "material.png",
            "低置信区": follow / "ambiguity.png",
        },
    )
    original = card(
        source("clean"), "原草图", blind="底稿", ratio="649 / 765", links={"摄入原件": source("sketch")}
    )
    test = [original] + [a1card(k, v) for k, v in by_tag(a)]
    sections = [
        grid("paint-01", test, 3),
        *reveal(
            call(
                "线保住了，眼神还空着",
                "两张直接稿都没把大面积白纸上成目标色。平涂保住发卡原笔迹、下颌和嘴，但把眼睛填成绿色圆片，手、发、袖相交处多次误填。"
                "两次借明暗的改动都很小，去掉这层几乎看不出区别。原角度只够继续试表情。",
                True,
            ),
            table(["明暗来源", "变化像素", "色差中位数", "95% 分位", "越界像素"], colour_numbers()),
            text(
                "统计口径为同一像素 RGB 三个通道的最大绝对变化，范围 0 到 255。只在有变化的像素上求分位数。两次都只向确认的头发和衣料转移低频明暗。共用一份平涂，只计一次。"
            ),
            detail(
                "查分区、空白与原墨的完整性",
                grid(
                    "flat-diagnosis",
                    [
                        card("flat/bases.png", "平涂覆盖"),
                        card("flat/uncertainty.png", "部件相互冲突"),
                        card("flat/unresolved.png", "未定区域"),
                    ],
                ),
                stats(
                    (str(q["regions"]), "分区"),
                    (format(q["unfilled"], ","), "未填像素"),
                    (format(q["ambiguous"], ","), "冲突标记像素"),
                    (str(len(q["hidden_joins"])), "隐藏接缝"),
                ),
                leak_table(q),
                text(
                    "各格为从脸颊测试点能到达的像素数。碰到画布外缘就记为漏出。阈值升高后，弱线和蓝稿挡不住联通。最后的分区还用了几何和邻域判断。"
                ),
                text(
                    "原画裁切 649 × 765。旧摄入中实际使用了 27 个几何点，包括发卡、眼和两手。未沿用旧侧别。早期说明里曾误写 26 个，以存档内列出的完整点名为准。分线、区域先验和阈值都经过这张草图的开发调试。"
                ),
                text(
                    "初版 ORA 把图层裁到了非透明边界，丢了 43,605 个完全透明像素的 RGB。完整画布版补回了它们。重开后原墨、原蓝线逐像素相同，合成画面前后没有可见变化。图卡同时保留初版文件。"
                ),
                files(
                    {
                        "旧点名和接缝": "flat/report.json",
                        "原墨测量": "ink-review/measurements.json",
                        "分区细目": "flat/areas.json",
                        "评阅原文": "decisions/A1/read.json",
                    }
                ),
            ),
            head(
                "另试一次，眼睛能不能留住原来的注视",
                "以下操作发生在 A1 判读锁定后，不替换正式结果，也没有进入续画母稿。",
            ),
            grid("wash-compare", [original, a1card("flat", a["flat"]), extra], 3),
            slider("平涂", "加入明暗与瞳心", "flat/flat.png", follow / "wash.png"),
            text(
                "用旧点给发束、手和衣袖划出大致范围，在原线与蓝稿间搜索连续边界，再向颜色不确定的区域扩散。两眼瞳心取自虹膜内蓝色痕迹的加权中心。"
                "脸、发和衣服的明暗都在原墨下面，淡化后的辅助线可以关闭。没有补描下颌。"
            ),
            text(
                "这份稿子经过看图后反复修改算法和参数。它依赖这张草图的布局。右手缺的线和丝带尾部仍有多种解释，不具备自动换角度的证据。"
            ),
            detail(
                "补充实验也留下了误填",
                grid(
                    "wash-failures",
                    [
                        card("exploration/wash-01/quick.png", "第一次分区", review="水手领穿过发束。"),
                        card(
                            "exploration/wash-02/quick.png",
                            "加入发束前后顺序",
                            review="头顶缎带缺了一块，衣领变成整团。",
                        ),
                        card(
                            "exploration/wash-03/quick.png",
                            "跟随蓝稿外沿",
                            review="蝴蝶结大形恢复，领带下沿僵直。",
                        ),
                        card(
                            "exploration/wash-04/quick.png",
                            "引入领结和衣领",
                            review="画面左手被深蓝色覆盖。",
                        ),
                        card("exploration/glaze-01/wash.png", "首版明暗"),
                        extra,
                    ],
                    3,
                ),
                files(
                    {
                        "原墨层的散列": follow / "wash.json",
                        "渲染过程": follow / "glaze.py",
                        "颜色分区": WORK / "exploration" / review["study"] / "prepare.py",
                    }
                ),
            ),
        ),
    ]
    layer = WORK / "exploration/matte-03"
    meta = read(layer / "wash.json")
    latest = card(
        layer / "wash.png",
        "第二次补色 · 保留原墨",
        code="S02",
        tag="后续探索",
        ratio="649 / 765",
        baseline=source("clean"),
        review="蓝色辅助线调低了。手腕和发束分开一些，画面右侧指关节的结构还没有足够的线索。",
        links={
            "32 层工程": layer / "wash.ora",
            "原墨核对": layer / "wash.json",
            "边界估计": layer / "strata.py",
        },
        views={
            "去明暗": layer / "no-light.png",
            "去蓝线": layer / "no-blue.png",
            "去瞳心": layer / "no-pupil.png",
            "色块底": layer / "material.png",
            "低置信区": layer / "flagged.png",
        },
    )
    sections += reveal(
        head("袖口和发束交叠的地方，哪些线索能信"),
        grid(
            "from-blue",
            [
                extra,
                card(
                    "exploration/matte-02/wash.png",
                    "蓝色辅助线偏重",
                    code="S01b",
                    review="两只手下缘和肩线有重影，画面右侧发束和臂弯容易连读。",
                ),
                latest,
            ],
            3,
        ),
        slider("原稿", "第二次补色", source("clean"), layer / "wash.png"),
        text(
            f"用墨线和蓝色草线共同找衣领和手腕的轮廓，再压低相互矛盾的辅助线。红色图中标出 {meta['uncertain']:,} 个边界或归属不确定的像素。这是程序提出的疑点，不能据此统计误填率。"
        ),
        detail(
            "原稿重开时保留了什么",
            grid(
                "original-proof",
                [
                    card(layer / "no-light.png", "平色和原墨"),
                    card(layer / "no-blue.png", "关闭辅助笔触"),
                    card(layer / "flagged.png", "有疑义的地方"),
                ],
            ),
            text(
                "第一次导出用了 37 层，超过画室读取器的 32 层限制。随后把十张独立光影底片归入五组，原底片另存。重开后分别比较墨层和原始蓝线，包括完全透明处，RGBA 差异均为零。"
            ),
            files(
                {
                    "原始参数": layer / "matte.py",
                    "边界与笔画": WORK / "exploration" / meta["study"] / "paths.json",
                    "图层顺序": layer / "wash.ora.json",
                    "上色稿": layer / "wash.png",
                }
            ),
        ),
    )
    sections += reveal(*late_tilt())
    if after:
        ref = WORK / "review/held-01"
        r = read(ref / "evidence.json")["results"]
        rows = []
        for k, name in (
            ("new", "这次的补色"),
            ("old", "旧稿 · 去掉界面"),
            ("old_isotropic", "旧稿 · 按图高等比"),
        ):
            face = r[k]["regions"]["face"]
            grip = r[k]["regions"]["two_grips"]
            rows.append(
                [
                    name,
                    pct(face["matched_2"]),
                    pct(grip["matched_2"]),
                    pct(face["away_4"]),
                    pct(grip["away_4"]),
                ]
            )
        sections += reveal(
            head(
                "把脸和手分开看，旧稿保留了什么",
                "锁定所有晴汐稿件后才在本轮打开旧上色文件。开发者以前在对话里见过，不能称为独立盲测。",
            ),
            big(ref / "face.png", "原草图　／　本轮补色　／　旧上色稿"),
            big(ref / "hands.png", "同样的顺序。看画面右手的指尖、腕口与发梢"),
            text(
                "旧稿在脸上沿用了很多笔迹，发卡、眼睫、嘴和下颌能互相对上。到了握发的地方，它重新决定了手指从哪侧绕过头发、袖口如何接手腕。本轮只在原墨下面补色，这个限制也把结构上的歧义保留下来了。"
            ),
            detail(
                "换一个位置，保线的意义会变",
                grid(
                    "held-a",
                    [
                        original,
                        latest,
                        card(
                            ref / "old-aligned.png",
                            "旧上色参考",
                            ratio="649 / 765",
                            links={"旧图原件": "held/painted.jpg"},
                        ),
                    ],
                    3,
                ),
                slider("原稿", "旧稿 · 仅审图", source("clean"), ref / "old-aligned.png"),
                table(["稿件", "脸附近保留线索", "握发处保留线索", "脸附近新暗线", "握发处新暗线"], rows),
                text(
                    "保留线索指原墨像素两像素内能找到暗线的比例。新暗线指成图暗线离原墨超过四像素的比例。前者分母是原墨，后者分母是各成图的暗线。区域由旧标记点附近的圆近似，包含附近的发束和衣料。"
                ),
                pair(
                    big(ref / "new-trace.png", "这次 · 橙色离原墨较远"),
                    big(ref / "old-trace.png", "旧稿 · 青绿靠近原墨"),
                ),
                text(
                    "旧图去掉右侧界面缩至 649 × 765，另以等比裁切检查误差。阴影、叠线和画布压缩也会产生暗线。比例只提示哪里需要看图，无法证明一笔出自谁，更不能用来评美术质量。转正的发卡另按人物自身左侧检查。"
                ),
                files(
                    {
                        "局部明暗核对": ref / "evidence.json",
                        "交卷记录": "post-a-seal.json",
                        "旧图进入审图的时刻": "held/admission.json",
                        "原墨核验": layer / "wash.json",
                    }
                ),
            ),
        )
    return section(
        "angle",
        "01    /    COLOUR",
        "不转头，先把原稿上色",
        "看两眼、下巴和金色发卡，再沿两束长发看到手指。只在这个角度，发卡以原笔迹为准。五张候选里有两张从模型原图直接裁回。",
        *sections,
    )
