"""B. Give both kinds of editor the same close-up and the whole scene."""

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
    link,
    pair,
    pct,
    raw,
    reveal,
    section,
    slider,
    stats,
    table,
    text,
)
from .session import WORK, check, read, source

TITLES = {"glance": "抬眼", "think": "思考"}
SOURCE = {"glance": "desk", "think": "front"}
ARMS = {"flat": "平面局部", "layers": "分层引导"}
ORDER = ("glance", "think")


def cost_table():
    records = read(WORK / "accounts/account.json")["breakdown"]
    rows = []
    for g in ORDER:
        for k, v in by_tag(answers(g)):
            if k.startswith("control/"):
                continue
            fee = records[g]["costs"][k]
            params = read(WORK / "composites" / k / "receipt.json")
            rows.append(
                [
                    link(v["label"], WORK / "composites" / k / "receipt.json"),
                    TITLES[g],
                    ARMS[fee["arm"]],
                    str(fee["seed"]),
                    f"{params['edit_px']:,} / {params['authorized_px']:,}",
                    f"{params['raw_outside_vs_codec_px']:,}",
                    str(params["outside_px"]),
                    f"{fee['guide']:.3f}",
                    f"{fee['cold_worker']:.2f}",
                    f"{fee['composite']:.2f}",
                    f"{fee['paid_per_edit']:.2f}",
                ]
            )
    return table(
        [
            "稿件",
            "任务",
            "路径",
            "种子",
            "实改 / 上限",
            "原解码区外差",
            "交稿越界",
            "准备 s",
            "冷进程 s",
            "合成 s",
            "合计 s",
        ],
        rows,
    )


def action_card(g, k, v):
    name = SOURCE[g]
    p = WORK / "anon" / g
    code = v["label"]
    views = {"整张原画中的效果": p / (code + "-scene.png")}
    base = {"成稿": source(name + "_crop"), "整张原画中的效果": source(name)}
    links = {}
    if k.startswith("control/"):
        title = "对照 · 没有变化" if k == "control/same" else "对照 · 同机位的另一动作"
        tone = ""
        tag = "无需采样"
        if k == "control/other":
            links["另一动作的做法"] = p / "counterfactual.json"
    else:
        _, arm, seed = k.split("-")
        title = ARMS[arm] + " · " + seed
        tone = "bad"
        tag = "未通过"
        run = WORK / "composites" / k
        edits = WORK / "edits-v3" / (g + "-" + arm)
        views.update(
            {
                "原始解码": run / "raw.png",
                "撤掉模型": edits / "draft.png",
                "只借明暗": run / "tone-only.png",
                "允许范围": edits / "cap.png",
                "修改差异": run / "delta-x3.png",
                "编解码基线": run / "codec.png",
                "缩略图": run / "thumbnail.png",
            }
        )
        for q in ("原始解码", "撤掉模型", "只借明暗", "编解码基线"):
            base[q] = source(name + "_crop")
        links.update(
            {
                "分层稿": run / "edit.ora",
                "原始 1024": raw(k),
                "整幅": run / "edit.png",
                "合成核验": run / "receipt.json",
                "恢复记录": WORK / "replay" / k / "check.json",
            }
        )
    return card(
        p / (code + ".png"),
        title,
        code=code,
        tag=tag,
        tone=tone,
        views=views,
        baseline=base,
        review="初读为「" + v["action"] + "」。" + v["read"],
        links=links,
        ratio="1",
    )


def frames(g):
    name = SOURCE[g]
    close = source(name + "_crop")
    full = source(name)
    prefix = "G" if g == "glance" else "T"
    phrase = (
        "她在写字。眼睛能不能越过纸面，看到对面的人？"
        if g == "glance"
        else "她看着对面。哪一格里，她像是停下来想事情？"
    )
    return [
        head(
            phrase,
            "先看原画再比较六格。每题混入一个没有变化的版本和另一个动作。点开局部后，按住 P 与同一张原稿交替看。",
        ),
        pair(big(full, prefix + "　整幅原画"), big(close, prefix + "　原稿局部")),
        grid("edit-" + g, [action_card(g, k, v) for k, v in by_tag(answers(g))], 3),
    ]


def gauge():
    obs = read(WORK / "eye-review/motion.json")["items"]["think"]
    rows = []
    for k, note in by_tag(answers("think")):
        if k.startswith("control/"):
            continue
        cells = [note["label"]]
        for eye in obs[k]["eyes"]:
            m = eye["pupil"]
            cells.append(f"({m['x']:+.1f}, {m['y']:+.1f})")
        rows.append(cells)
    return detail(
        "近看像在移动，缩回去还读得到吗",
        table(["思考稿", "画面左眼 · 位移 px", "画面右眼 · 位移 px"], rows),
        text(
            "以 300 像素原裁切为基准，用眼睛内部可跟踪斑点的光流估计，右为正、下为正。分层两张的虹膜都向左下走了，平面稿几乎没走。光流会混入高光和眼睑，无法给出视线落点。写字机位的远眼太小，光流不够可信。"
        ),
        files(
            {
                "眼部运动原始测量": "eye-review/motion.json",
                "第一题的匿名整图": "anon/glance/full.png",
                "第二题的匿名整图": "anon/think/full.png",
            }
        ),
    )


def isolate():
    records = read(WORK / "accounts/account.json")["breakdown"]
    control = read(WORK / "exploration/cpu-inputs/result.json")["rows"]
    warm = read(WORK / "exploration/cpu-times/result.json")["rows"]
    rows = []
    for g in ORDER:
        times = warm[g]["times"]
        same = control[g]["tools"]
        check(all(x["ORA_vs_flat"] == 0 for x in same.values()), "Ablation drift")
        p = records[g]["payback"]
        rows.append(
            [
                TITLES[g],
                f"{p['incremental_s']:.3f}",
                str(same["actual_input"]["ORA_vs_flat"]),
                str(same["actual_mask"]["ORA_vs_flat"]),
                *[f"{times[k]['median']:.3f}" for k in ("recompute", "reopen", "resident")],
            ]
        )
    return [
        head("能把眼睛移开，靠的是哪一步"),
        call(
            "相同的动作算法，从平面图也能算出同一份输入",
            "正式两条路同时改变了资料的保存方式和动笔前的引导。追加对照给平面图也做一次完全相同的动作预处理，两道题送到采样前的底图和蒙版都逐像素相同。原先的差别不能单独归给分层。",
        ),
        table(
            ["任务", "一次建库 s", "输入像素差", "蒙版像素差", "当场重算 s", "重开分层 s", "留在内存 s"],
            rows,
        ),
        text(
            "用同一原稿、同一动作算法，在已启动的进程里分别测 12 次，列中位数。内存常驻每次省约 0.07 秒，重开分层和当场重算很接近。该试验只做到采样前，无额外模型请求。"
        ),
        detail(
            "八次尝试，原解码和交稿分开算",
            cost_table(),
            text(
                "每稿一次采样。平面组当场定位眼眉并做蒙版，分层组另加局部移动引导。两条路的编辑上限、模型参数和贴回方式一样。实改、上限与交稿越界来自 1254 × 1254 原画，原解码区外差来自 300 × 300 裁片与该次编解码基线的比较。每个像素任一通道变化即计入。"
            ),
            text(
                "合计为单张引导、独立后端进程和合成三者之和，进程含装载与解码。相同引导实际只准备一次，此处按单张重做估算。共享编码、建库、研究调试和人工看画时间均另计或未拆分。四对没有双方都合格的一对，不能计算第几次回本。"
            ),
            files(
                {
                    "相同动作对照": "exploration/cpu-inputs/result.json",
                    "热运行时间": "exploration/cpu-times/result.json",
                    "逐项费用": "accounts/account.json",
                    "逐次采样": "accounts/jobs.csv",
                    "原始比较表": "boundary-review/report.json",
                }
            ),
        ),
    ]


def retouch():
    home = WORK / "exploration/inlay-13"
    options = []
    for g in ORDER:
        for i, (k, t) in enumerate([("low", "轻"), ("mid", "中"), ("high", "重")]):
            key = g + "-" + k
            name = SOURCE[g]
            options.append(
                card(
                    home / (key + "-crop.png"),
                    TITLES[g] + " · " + t,
                    code=("G" if g == "glance" else "T") + str(11 + i),
                    baseline={"成稿": source(name + "_crop"), "全景": source(name)},
                    views={
                        "全景": home / (key + ".png"),
                        "差异": home / (key + "-delta.png"),
                        "虹膜取样": home / (key + "-iris.png"),
                        "局部范围": home / (key + "-areas.png"),
                    },
                    links={"分层稿": home / (key + ".ora"), "原尺寸": home / (key + ".png")},
                )
            )
    return [
        head(
            "关掉生成器，移动眼睛内部的笔触",
            "这组在主测判读封存后、历史修稿开放前完成。取原画里的虹膜和睫毛，分别控制眼睑与瞳心，保留被刘海挡住的部分。三档力度是开发对照。",
        ),
        grid("inlay-calibration", options, 3),
        pair(
            slider("写字原眼神", "抬眼 · 中", source("desk_crop"), home / "glance-mid-crop.png"),
            slider("正面原眼神", "思考 · 中", source("front_crop"), home / "think-mid-crop.png"),
        ),
        text(
            "写字那一格，近眼起来了，远眼仍像一小片折角。正面中档更耐看，放回全景却仍容易读成在看电脑。它只证明能细调这一张眼神。"
        ),
        detail(
            "画坏的地方与载入过的历史参考",
            grid(
                "old-far",
                [
                    card("exploration/inlay-11/glance-mid-crop.png", "早稿 · 近眼折角"),
                    card(home / "glance-mid-crop.png", "后稿 · 远眼仍挤"),
                    card("continuity/history/desk-crop.png", "旧修稿 · 写字"),
                    card("exploration/inlay-11/think-mid-crop.png", "早稿 · 正面"),
                    card(home / "think-mid-crop.png", "后稿 · 正面"),
                    card("continuity/history/front-crop.png", "旧修稿 · 正面"),
                ],
                3,
            ),
            text(
                "两张旧修稿直到本题生成、复核及上述局部版本封存后才用于比较。旧稿也可以有错，不按像素答案判分。"
            ),
            pair(
                big("history-coverage/desk-regions.png", "写字 · 红色为允许区外的旧稿改动"),
                big("history-coverage/front-regions.png", "正面 · 同一规则"),
            ),
            history_stats(),
            text(
                "即使扣掉细小色差，旧修稿仍改了这次没有放开的地方，主要在远眼与刘海交接、眉头周围。先标清前景发丝、露出的眼白和眉下阴影，再为这些地方单独留出修正余地。只增大整个蒙版容易把头发一起改掉。"
            ),
            files(
                {
                    "补充试验": home / "report.json",
                    "原来改了哪里": "history-coverage/counts.json",
                    "交卷记录": "replay/seal-b.json",
                    "历史打开前的补充记录": "post-b-seal.json",
                }
            ),
        ),
    ]


def history_stats():
    counts = read(WORK / "history-coverage/counts.json")["cases"]
    rows = []
    for g in ORDER:
        for row in counts[g]["thresholds"]:
            if row["threshold"] not in (8, 32):
                continue
            rows.append(
                [
                    TITLES[g],
                    f"> {row['threshold']}",
                    f"{row['count']:,}",
                    f"{row['outside']:,}",
                    pct(row["fraction"]),
                    str(row["outside_by_gt_3"]),
                ]
            )
    return table(["历史修图", "最大通道差", "计入像素", "落在新允许区外", "占比", "超出 3 px"], rows)


def replay():
    a = "think-layers-1729"
    sub = WORK / "continuity" / a
    h = WORK / "composites" / a / "crop.png"
    p = WORK / "continuity/think-flat-1729"
    return [
        head("关掉生成器，接着说下一句", "先从工程重组刚才的结果，再只换嘴。比较时保留同一个眼神。"),
        grid(
            "replay-parts",
            [
                card(h, "思考题原交稿", code="T04", baseline=source("front_crop")),
                card(
                    sub / "mouth-half-crop.png",
                    "旧嘴型 · 微张",
                    baseline=h,
                    links={"重组工程": sub / "mouth-half.ora"},
                ),
                card(
                    sub / "mouth-open-crop.png",
                    "旧嘴型 · 开口",
                    baseline=h,
                    links={"重组工程": sub / "mouth-open.ora"},
                ),
            ],
            3,
        ),
        stats(
            ("8 / 8", "眼神重开和回滚一致"),
            ("4 × 2", "正面眼神与现成嘴型组合"),
            ("0", "换嘴影响眼部的像素"),
            ("0", "追加模型调用"),
        ),
        text(
            "四张正面稿都能保留眼神，复用同底图的两个嘴型。写字机位缺同底图嘴型，四张都拒绝跨机位借用。恢复存过的画面、换用现成部件和画出没见过的动作分开记账。"
        ),
        detail(
            "眨眼、两个嘴型和错底图",
            grid(
                "switch-conflicts",
                [
                    card("continuity/glance-flat-1729/blink-crop.png", "写字机位 · 单独眨眼"),
                    card(p / "blink-mouth-half-crop.png", "正面 · 眨眼与微张嘴"),
                    card(p / "blink-mouth-open-crop.png", "正面 · 眨眼与开口"),
                ],
                3,
            ),
            text(
                "同一次演出里，冲突的眼神和眨眼、两个嘴型都被拦下。错误母稿指纹、错机位及未获允许的交叠也会被拒绝。原稿里已经存在的闭眼和嘴型只在这一阶段开放。"
            ),
            files(
                {
                    "重组与互斥结果": "continuity/results.json",
                    "撤销与重做": "replay/seal-b.json",
                    "写字分层": "library/desk/parts.ora",
                    "正面分层": "library/front/parts.ora",
                    "写字件位": "library/desk/assignment.png",
                    "正面件位": "library/front/assignment.png",
                }
            ),
        ),
    ]


def ownership_review():
    a = WORK / "revision-test"
    proof = read(a / "assignment-01/report.json")
    check(proof["restored_all_rgba"] and not any(proof["difference"]), "Revision not reversible")
    return detail(
        "整张画没变，为什么分层还是错的",
        files({"打开四个像素的放大对照": a / "inspect-01/inspect.html"}),
        text(
            "桃子低头写字时，旧嘴层有 21 个像素。裁切框截断了下颌，末端四个点被收进嘴层。嘴角另两个点太少，被程序扔掉。先看完整笔迹，查相邻短线，得到 19 点。另一幅正面的 27 点没有改变。"
        ),
        text(
            "四份写字稿和四份正面稿都没有改动这些像素。用原机位记录的双眼位置，八份都得到同一分区。根据每张新稿上的眼神重新推算，写字平面稿 1729 会漏掉整个嘴层。"
        ),
        text(
            "给六个位置登记可撤销的归属更改，只在内存中修正、存为 ORA、重开、撤销，再存再开。全图没有任何变化，撤销后每一层的 RGBA 均还原。串用到另一机位、重复应用、提前撤销、夹带颜色更改均被拦下。原工程未改动。"
        ),
        text(
            "这个方案是在发现问题后制定的。它沿用旧条件估计笔迹，调高对比阈值时可能再漏掉小嘴角。它能防止把长轮廓在框边截成独立短线，还不能保证每一笔都有可靠归属。"
        ),
        files(
            {
                "完整连线与阈值": a / "strokes-01/report.json",
                "六点修改记录": a / "assignment-01/desk.delta.json",
                "开关与回滚": a / "assignment-01/report.json",
                "修改程序": a / "assignment-01/reslot.py",
                "放大视图核验": "page-tests/strokes-01/verified.json",
            }
        ),
    )


def performance():
    return section(
        "performance",
        "03    /    GAZE",
        "桃子把眼睛从纸上移开了吗",
        "每道题有两对独立尝试。注意被刘海挡住的那只眼睛，也留意嘴角有没有不该有的变化。",
        *frames("glance"),
        *frames("think"),
        *reveal(
            call(
                "四对都没通过。最接近的是 G06 和 T05",
                "G06 近眼抬起，远眼却和睫毛挤成一块。T05 有停下来想事的味道，眉头和眼神还撑不起这层区别。两个没动过的对照都被认出。这里是开发者事先隐藏标签后的初读，没有独立评者。",
                True,
            ),
            gauge(),
            *isolate(),
            *retouch(),
            *replay(),
            ownership_review(),
        ),
    )
