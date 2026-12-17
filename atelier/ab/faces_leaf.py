"""Portrait selection, paired controls and their explicitly unscored repairs."""

from .display import (
    big,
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
    table,
    text,
    by_tag,
)
from .leaves import answers
from .mechanisms import abstain, geometry
from .session import WORK, read


NAMES = {"Q0": "直接画正面", "Q1": "宽区重画", "Q2": "宽区重画＋分区与深度"}
SEEDS = ("1729", "2718", "3141")


def portrait_card(k, v):
    d = WORK / "portraits" / k
    _, arm, seed = k.split("-")
    tag, tone = (
        ("可试续画", "good")
        if v["continue"]
        else {"pass": ("止于草稿", ""), "reject": ("淘汰", "bad"), "unknown": ("存疑", "bad")}[v["gate"]]
    )
    modes = {"模型原图": raw(k), "缩略图": d / "thumbnail.png", "定位检查": d / "checks.png"}
    if arm != "Q0":
        modes.update(
            {
                "局部底稿": "guides/partial/base.png",
                "允许修改": "guides/partial/mask.png",
                "合成差异": d / "difference-x3.png",
                "编解码漂移": d / "codec-x3.png",
            }
        )
    return card(
        d / "portrait.png",
        arm + " · " + NAMES[arm] + " · " + seed,
        code=v["label"],
        tag=tag,
        tone=tone,
        review=v["read"],
        ratio="1",
        views=modes,
        links={"原始解码": raw(k), "工程": d / "portrait.ora", "检查": d / "report.json"},
    )


def repaired_card(k, moves, trim):
    d = WORK / "exploration"
    f = moves[k]
    c = trim[k]
    orig = WORK / "portraits" / k / "portrait.png"
    rolled = WORK / c["parent"]
    cut = d / "trim-03" / (k + ".png") if c["attempt"] else rolled
    desc = f"估测眼轴 {f['initial']:+.1f}°"
    files = {}
    modes = {"原候选": orig}
    if f["corrected"]:
        desc += f" → {f['final']:+.1f}°"
        modes["只校正歪头"] = rolled
        modes["校正差异"] = d / "roll-02" / (k + "-change.png")
        files["旋转工程"] = d / "roll-02" / (k + ".ora")
    if c["attempt"]:
        desc += f"。发卡附近另改 {c['changed']:,} 像素"
        files["发卡工程"] = d / "trim-03" / (k + ".ora")
        modes["发卡修改区"] = d / "trim-03" / (k + "-scope.png")
    return card(
        cut,
        k[3:].replace("-", " · "),
        ratio="1",
        review=desc + "。",
        links=files,
        views=modes,
        baseline=orig,
        tag="另试",
    )


def ctrl_grid():
    x = read(WORK / "a2-control/measures.json")
    rolls = read(WORK / "exploration/roll-02/report.json")["rows"]
    t = []
    for seed in SEEDS:
        q = x["pairs"][seed]["scores"]
        t.append(
            [
                seed,
                *[f"{rolls['A2-' + method + '-' + seed]['initial']:+.1f}°" for method in NAMES],
                *[f"{q[name]['mean']:.2f}" for name in ("figure", "hair", "skin")],
            ]
        )
    return table(["种子", "Q0 眼轴", "Q1 眼轴", "Q2 眼轴", "Q1 ↔ Q2 人物", "头发", "皮肤"], t)


def stability_diagnostic():
    source = WORK / "review/stability-02/report.json"
    r = read(source)
    counts = r["counts"]
    rel = r["relative"]

    def summary(row):
        return [
            f"{row['median']:.2f}",
            f"{row['q90']:.2f}",
            *(str(row["counts"][str(k)]["conservative"]) for k in [1, 2, 4]),
        ]

    rows = [
        [title, str(row["n"]), *summary(row)]
        for title, row in [
            ("眼窗外 · 原位置", counts["outside"]),
            ("其中嘴附近 · 原位置", counts["lips_window"]),
            ("同一组 · 随嘴定位", rel["lips"]["relative"]),
            ("眼窗内 · 原位置", counts["eyes_window"]),
            ("同一组 · 随近眼上睫定位", rel["L_lash"]["relative"]),
        ]
    ]
    return detail(
        "把同一段原线带到三个转头假设里，它落在同一个地方吗",
        text(
            "用 20°、30°、40° 三种假设，把 30° 底稿上每个较强原墨像素，沿原来那块三角形追到其余两处。下表用三处中最远两点的距离量跨度。单位为 1024 方图上的像素。"
        ),
        table(["部分", "起始点数", "中位跨度", "90% 分位", "≤ 1 px", "≤ 2 px", "≤ 4 px"], rows),
        text(
            "例子很小。嘴附近 99 点在画布上的位置会变，跟随嘴部定位点移动后，最大跨度只剩 0.64 像素。近眼上睫的定位点只能带稳一部分，眼窗整体的中位跨度反而变大。眼区不能当一张贴纸搬运。"
        ),
        text(
            "最右三列另要求来源唯一、点在三角形内、三个角度都接受该片，且在相同窗口内仍有足够浓的笔迹。因此嘴附近最后只计入 68 点。窗口可能同时含有鬓发或腮红。跨度衡量对转头假设的敏感程度，真实位置和遮挡仍未知。"
        ),
        text(
            "我把这次蒙版也送进了新的采样前检查。若声明眼窗外 533 点须原样保留，同时放开双眼，它会在提交前拦截。533 点全可改。这里没有追加一张图或事后改变原测试的判分。"
        ),
        files(
            {
                "三种角度数据": source,
                "检查程序": "review/stability-02/source.py",
                "初次封存异常": "review/stability-01/failure.json",
            }
        ),
    )


def trace_original():
    place = WORK / "review/support-02/report.json"
    material = read(place)
    w = material["weights"]
    blocks = [
        ("figure", "引导人物"),
        ("background", "引导背景"),
        ("strong", "原墨残片 · 较强"),
        ("strong_eyes", "其中眼部窗口"),
        ("pin", "发卡区域"),
    ]
    table1 = [
        [
            title,
            f"{w[k]['pixels']:,}",
            f"{w[k]['locked']:,}",
            f"{w[k]['max_prediction']:,}",
            f"{w[k]['mean_back_fraction'] * 100:.3f}%",
        ]
        for k, title in blocks
    ]
    table2 = []
    for k, v in material["cases"].items():
        z = v["strong_direct_effect"]
        a = v["axis"]
        table2.append(
            [v["label"], k[3:], f"{a['distance']:.1f}", str(z["changed"]), str(z["over_8"]), str(z["max"])]
        )
    count = w["strong_eyes"]["pixels"]
    return [
        call(
            "原定的局部补画，实际把整个人物都交给了模型",
            f"两路共用的底稿带入 {w['strong']['pixels']:,} 个较强原墨像素。其中位于眼部窗口的 {count:,} 个在最后合成时全部取自模型输出。金夹区域也一样。画布上完全不能改的部分，全在引导图的背景里。",
            True,
        ),
        text(
            "部分正稿进入过模型。它可能引导了整张画的生成。这里单独核对的是最后合成时还能直接带回多少原线。六张交稿都无法回答锁住正确笔迹、只补未知区域能否成功。"
        ),
        detail(
            "逐像素追查原线、蒙版和最后一次合成",
            grid(
                "ink-location",
                [
                    card("registration/fragments.png", "原墨投影"),
                    card("guides/partial/base.png", "实际底稿"),
                    card("guides/partial/mask.png", "白色完全取模型输出"),
                ],
                3,
            ),
            table(["区域", "像素", "完全锁定", "全取模型", "底稿平均权重"], table1),
            text(
                "分区取自生成前的引导图。眼区用原蒙版中的矩形窗口，可能也有附近的头发。较强指投影权重大于 0.20，按量化前原定义重算。几行之间有包含关系，不能相加。"
            ),
            table(["稿件", "路径", "眼轴中点偏移 px", "残片有直接贡献 px", "差值 > 8", "最大差值"], table2),
            text(
                "六次输入与存档比对一致。按实际蒙版混合模型图和部分正稿，可逐像素复现六张交稿。只在较强残片处固定模型输出和蒙版，计算最后混合时去掉原墨的通道差。这里没有重新采样，不能借此推断去掉整个条件的效果。"
            ),
            text(
                "偏移以底稿两处上睫参考点的中点为起点，终点取成图估算的眼睑中心连线中点。两者定义略有差别，只能估计错位。AH09 约偏 79 像素，直接把旧眼线压回原位有重影风险。"
            ),
            text(
                "附加核查初次要求模型导出的蒙版预览与输入的非零范围完全相同，检查未过。预览比输入最多低一个灰阶。每张有 15,646 个背景边缘像素从 1 变成 0，人物上没有这类出入。实际合成用输入蒙版。"
            ),
            files(
                {
                    "逐项数据": place,
                    "计算方法": "review/support-02/source.py",
                    "初次检查中断": "review/support-01/failure.json",
                    "眼轴估计": "exploration/sight-01/check.json",
                }
            ),
        ),
        stability_diagnostic(),
    ]


def portrait():
    a = answers("A2")
    scored = read(WORK / "verdict/screening.json")["a"]
    source_grid = grid("portraits", [portrait_card(k, v) for k, v in by_tag(a)], 3)
    rows = []
    for arm, title in NAMES.items():
        m = scored["arms"][arm]
        rows.append(
            [
                arm + " · " + title,
                f"{len(m['ok'])} / {len(m['seen'])}",
                f"{m['n']} / {len(m['seen'])}",
                str(len(m["rescue"])) if arm != "Q0" else "基线",
                "、".join(str(i) for i in m["lost"]) or "—",
            ]
        )
    rows.append(["Q3 · 原稿局部修复", "未作画", "缺测", "缺测", "缺测"])
    moves = read(WORK / "exploration/roll-02/report.json")["rows"]
    trim = read(WORK / "exploration/trim-03/report.json")["rows"]
    extra = [
        repaired_card(k, moves, trim) for k in sorted(trim) if moves[k]["corrected"] or trim[k]["attempt"]
    ]
    q = "A2-Q1-2718"
    hero = [
        portrait_card(q, a[q]),
        card(
            "exploration/roll-02/" + q + ".png",
            "只调整倾斜",
            review="双眼基本回平，肩膀和手仍在原处。金夹分叉还在。",
            ratio="1",
        ),
        repaired_card(q, moves, trim),
    ]
    grouped = [
        grid(
            "seed-" + seed,
            [portrait_card("A2-" + arm + "-" + seed, a["A2-" + arm + "-" + seed]) for arm in NAMES],
            3,
        )
        for seed in SEEDS
    ]
    return section(
        "portrait",
        "02    /    FRONT",
        "把晴汐画正，也要留下她的迟疑",
        "她在听对面的人说话，像是想开口又犹豫了。需要平视的正面头肩，金夹在她自己的左边，也就是画面的右边。"
        "看看哪一张能接下一句戏。",
        source_grid,
        *reveal(
            call(
                "只留下一张可试续画的草稿",
                "AH03 的双耳、眼轴与颈肩都成立，眼下的留白和小嘴还有原稿的神态。额发过于整齐，脸偏尖，衣领和手的蓝稿没清。"
                "它是按预先写好的顺序从达标项里取出的唯一候选。另两张过了朝向和发卡检查，却没有通过整体判读。",
            ),
            table(["每路各三次", "硬条件过", "可续画", "救回 Q0 失败", "丢掉 Q0 成功的种子"], rows),
            text(
                "Q0 只用草图参考直接生成。Q1 和 Q2 从同一份部分正稿起步，实际放开了整个人物。以各自三个种子分别统计。"
                "只有 2718 有一张可续画稿，也没有一次救回。未达到至少两个不同种子可用且救回一次的复核门槛。作者采用情况尚未记录。"
            ),
            detail("按种子并排检查九张图", *grouped),
            files(
                {
                    "最初的匿名板": "anon/A2/board.png",
                    "脸部原尺寸 1": "anon/A2/details-1.png",
                    "脸部原尺寸 2": "anon/A2/details-2.png",
                    "脸部原尺寸 3": "anon/A2/details-3.png",
                    "判读原文": "decisions/A2/read.json",
                    "入选逻辑与结果": "verdict/screening.json",
                }
            ),
            head(
                "眼轴拉平了，发束却变成了带子",
                "同一行比较 2718。Q1 的低头侧倾比题面多了，Q2 头抬正，但攥发的动作消失。",
            ),
            grid(
                "impact",
                [portrait_card("A2-" + arm + "-2718", a["A2-" + arm + "-2718"]) for arm in NAMES],
                3,
            ),
            ctrl_grid(),
            text(
                "角度取左右上眼睑估测中心的连线，负值表示画面右侧更高。只描述歪头程度，无法确认转脸或俯仰。"
                "最后三列用共用分区图，在原始解码上逐通道求绝对差再取平均，量程 0 到 255。分区是引导位置，并不等于最终的人体像素。"
            ),
            detail(
                "核对是否真的只开关了分区与深度控制",
                grid(
                    "sensitivity",
                    [card("a2-control/" + s + "-x3.png", s + " · 差异放大三倍") for s in SEEDS],
                ),
                text(
                    "每对只将控制强度由 0 改为 1。实际送入的底稿、种子、视文缓存、正负条件底张量、蒙版和编解码输入一致。两路条件中控制张量都从零变成非零。"
                    "有控制时额发和头饰更容易收敛到同一种形状。只能说三次都发生了这种变化。"
                ),
                files({"原始解码对照": "a2-control/measures.json", "计算程序": "a2-control/source.py"}),
            ),
            *trace_original(),
            geometry(),
            detail(
                "Q3 为什么一次也没有画",
                grid(
                    "rejected",
                    [
                        card(
                            "donors/A2-Q3-" + s + "/checks.png",
                            s + " · 未定位双眼",
                            links={"拒绝记录": "donors/A2-Q3-" + s + "/report.json"},
                        )
                        for s in SEEDS
                    ],
                ),
                text(
                    "事先的定位器依赖绿色占优的虹膜，三张偏灰的铅笔正脸全部在画前被拒。AH03 后来通过匿名判读，说明至少漏掉了一个可续画候选。"
                    "没有追补或挪用三个位置。Q0 加修一次与连画两次的费用、效果对比都缺测。"
                ),
                big(
                    "exploration/sight-01/board.png",
                    "另试 · 通过局部对比度找成对的上眼睑",
                    review="绿色弧线与点标出定位。读完结果后才开发，九张均能提出一对候选。坐标有误差，只能用于后续试验。",
                ),
                files(
                    {
                        "定位明细": "exploration/sight-01/check.json",
                        "首版定位器": "donors/A2-Q3-2718/frontcheck.py",
                        "另试程序": "exploration/sight-01/source.py",
                    }
                ),
            ),
            head(
                "后续试验 · 能否只修错的地方",
                "把九张候选全部交给同一程序。下面是 2718 的局部补画稿，它最接近想要的攥发动作。"
                "选择它作展示发生在判读之后，作品仍在正式失败表内。",
            ),
            grid("repair-head", hero, 3),
            slider(
                "原候选",
                "调整倾角并修发卡",
                "portraits/" + q + "/portrait.png",
                "exploration/trim-03/" + q + ".png",
            ),
            text(
                "先估计两眼的倾斜和下巴位置。在脸内整体旋转，靠近肩膀与画框逐渐停下。只对倾角超过 2° 且变形可控的四张生效。"
                "再从金色连通区估计夹子长轴，检测到分叉才清理短枝，沿周围发丝方向续回被遮区域。三张触发，一张同时动了两项。没有翻转整张图。"
            ),
            call(
                "这张值得留在下一次对照里",
                "眼轴接近平了，单夹更容易读，双颊、发量与小动作还在。仍有两耳不对称、发夹扣住哪一绺不够清楚、蝴蝶结与发丝交界线乱的问题。"
                "不能把修后这一张加进原来的成绩。",
            ),
            detail(
                "所有触发调整的候选和失败版本",
                grid("repair-variants", extra, 3),
                text(
                    "1729 的 Q1 仍在转脸，1729 的 Q0 仍裁掉头顶，Q2 的发尾也不会跟着长回来。判断单个错项可不可以自动修，比默认每张都能救更有用。"
                ),
                big("exploration/roll-02/board.png", "校正倾斜前后 · 全部九张"),
                grid(
                    "clamp",
                    [
                        card("exploration/trim-0" + s + "/detail.png", title)
                        for s, title in [
                            ("1", "第一次 · 填回痕迹"),
                            ("2", "第二次 · 估计轴线"),
                            ("3", "第三次 · 沿发丝续回"),
                        ]
                    ],
                    3,
                ),
                files(
                    {
                        "倾角与变形记录": "exploration/roll-02/report.json",
                        "发卡判定与改动": "exploration/trim-03/report.json",
                    }
                ),
            ),
            abstain(),
        ),
    )
