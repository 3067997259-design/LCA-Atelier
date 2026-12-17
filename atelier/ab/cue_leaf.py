"""A2 → B. Separate the pre-registered edits, the first exploratory reuse,
and the family of new parent drawings made after one author intervention."""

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
    href,
    link,
    pair,
    raw,
    reveal,
    section,
    slider,
    stats,
    table,
    text,
)
from .session import WORK, read, check
from .reuse_leaf import controls

CLIPS = WORK / "review/heads-01"
FIRST = WORK / "exploration/second-take"
NEW = WORK / "exploration/cast-01"
VERIFY = WORK / "exploration/cast-01-proof"
FORMAL = "A2-Q0-2718"
EXAMPLE = "A2-Q1-2718"
PAGE = "rehearsal/mix-01/rehearsal.html"
PAGE_CHECK = "rehearsal/verify-01/verified.json"
INITIAL = "transfer/parent/parent.png"


def movement(g, k, v):
    source = WORK / "anon" / g / (v["label"] + ".png")
    title = "同一张，没动过"
    modes = {}
    links = {}
    base = {"成稿": INITIAL}
    control = k.startswith("control/")
    if not control:
        _, arm, seed = k.split("-")
        stamp = WORK / "transfer" / k
        p = WORK / "transfer/prepared" / k
        title = ("平面局部" if arm == "flat" else "分层引导") + " · " + seed
        modes = {
            "局部放大": CLIPS / FORMAL / (k + ".png"),
            "原始解码": raw(k),
            "动作引导": p / "proposed.png",
            "修改区": p / "scope.png",
            "差异": stamp / "delta-x3.png",
            "缩略图": stamp / "thumbnail.png",
        }
        links = {"分层稿": stamp / "edit.ora", "保护检查": stamp / "report.json"}
        base.update({"局部放大": CLIPS / FORMAL / "initial.png", "原始解码": INITIAL, "动作引导": INITIAL})
    else:
        modes["局部放大"] = CLIPS / FORMAL / "initial.png"
    return card(
        source,
        title,
        code=v["label"],
        tag="对照" if control else "未通过",
        tone="" if control else "bad",
        review="初读为「" + v["action"] + "」。" + v["read"],
        ratio="1",
        baseline=base,
        links=links,
        views=modes,
    )


def check_moves():
    rows = []
    for g in ("eyes", "relief"):
        for k, note in by_tag(answers(g)):
            if k.startswith("control/"):
                continue
            r = read(WORK / "transfer" / k / "report.json")
            rows.append(
                [
                    note["label"],
                    f"{r['edit']:,}",
                    f"{r['allowed']:,}",
                    str(r["outside"]),
                    str(r["pin_change"]),
                    str(r["mouth_change"]),
                ]
            )
    return detail(
        "四张正式稿的边界与互换",
        table(["稿件", "实改像素", "允许上限", "越界", "发卡变化", "嘴部变化"], rows),
        text(
            "第二道题允许嘴和脸颊一起动。从读书切到放松，再恢复读书，两条路径的结果均与各自前稿逐像素相同。硬保护把范围外的原稿贴了回来。范围内一截头发被擦掉，单看越界计数发现不了。"
        ),
        pair(
            big("transfer/library/locator.png", "正式父稿上的定位"),
            big("transfer/library/normalized.png", "估计眼轴与眼部区域"),
        ),
        text(
            "原来的彩色瞳孔定位器漏掉了灰铅笔眼，补了明度与轮廓定位。这个修正发生在选中 AH03 之后，两组都用，旧定位失败留下了记录。"
        ),
        files(
            {
                "底稿来源": "transfer/parent/receipt.json",
                "建库": "transfer/library/meta.json",
                "分层父稿": "transfer/library/parts.ora",
                "对照条件": "transfer/pair-check.json",
                "互换与恢复": "transfer/switch.json",
                "看书初读": "decisions/eyes/read.json",
                "释然初读": "decisions/relief/read.json",
            }
        ),
    )


def initial():
    eyes = answers("eyes")
    relief = answers("relief")
    return [
        big(INITIAL, "AH03 · 正式续画的母稿", blind="这一张是底稿"),
        head("第一句　视线落到书页", "放大看瞳心和睫毛。嘴巴不参与。"),
        grid("transfer-eyes", [movement("eyes", k, v) for k, v in by_tag(eyes)]),
        head("第二句　听完回答，终于松了一口气", "这里可以连着改眉眼、脸颊和嘴。两题都含一个无改动对照。"),
        grid("transfer-relief", [movement("relief", k, v) for k, v in by_tag(relief)]),
        *reveal(
            call(
                "四张交稿都没过。R01 有动作，画面也坏得最明显",
                "E03 的瞳心往下移，睫毛也跟着垮了，神色像担忧。R01 确实像松了一口气，但眼眶一带变灰，刘海断开，皮肤和原画的铅笔颗粒接不上。",
                True,
            ),
            check_moves(),
            head(
                "再试一次，只动已有的笔触",
                "先判完正式题，随后做局部拆分与合成。这里仍用修订脸型之前的 AH03，未计入得分。",
            ),
            grid(
                "original-new",
                [
                    card(CLIPS / FORMAL / "before.png", "AH03　听着"),
                    card(
                        CLIPS / FORMAL / "prior-down.png",
                        "第一版 · 眼神落下",
                        baseline=CLIPS / FORMAL / "before.png",
                        links={"全图": FIRST / FORMAL / "down.png"},
                    ),
                    card(
                        CLIPS / FORMAL / "prior-rest.png",
                        "第一版 · 松气",
                        baseline=CLIPS / FORMAL / "before.png",
                        links={"全图": FIRST / FORMAL / "relief.png"},
                    ),
                ],
            ),
            text(
                "正式选出的 AH03 使用原题的范围限制。其余八张属于诊断对照，各按自己的脸定位。九张各做七个状态。重启以后读工程 81 次，均能从部件叠回存档画面。能还原的也包括原先过宽的眼距。"
            ),
            detail(
                "睫毛被拉成条、眼下高光变形的早稿",
                grid(
                    "early-errors",
                    [
                        card("exploration/lower-01/A2-Q1-2718-patch.png", "垂眼 · 拉出了竖纹"),
                        card("exploration/lower-06/A2-Q1-2718-patch.png", "垂眼 · 高光拖长"),
                        card("exploration/release-01/A2-Q1-2718-patch.png", "闭眼 · 残留横纹"),
                    ],
                ),
                files(
                    {
                        "七状态工程清单": FIRST / "production.json",
                        "恢复原始记录": "exploration/second-take-test/playback.json",
                        "第一版 AH03": FIRST / FORMAL / "acting.ora",
                        "第一版 AH09": FIRST / EXAMPLE / "acting.ora",
                        "作者意见记录": "feedback-01.json",
                    }
                ),
            ),
        ),
    ]


def face_numbers():
    all_rows = []
    eye_proof = WORK / "review/eye-proof-01/report.json"
    backing = read(eye_proof)
    samples = backing["counts"]
    total = 0
    for k, v in by_tag(answers("A2")):
        q = read(NEW / k / "cast.json")
        m = q["measurements"]
        f = q["face"]
        count = sum(x["core"] for x in f["proof"]["eyes"])
        delta = sum(x["different"] for x in f["proof"]["eyes"])
        total += count
        check(delta == 0, "Changed eye core")
        all_rows.append(
            [
                link(v["label"] + " · " + k[3:], NEW / k / "cast.json"),
                f"{m['interval']:.3f}",
                f"{f['ratio']:.3f}",
                str(f["motion"]),
                f"{backing['rows'][k]['chin_rise']:.1f}",
                f"{count:,}",
                str(delta),
                link("改脸", NEW / k / "proportion.ora"),
                link("表情", NEW / k / "acting.ora"),
            ]
        )
    return detail(
        "九张脸逐一对账 · 含全部工程",
        table(
            [
                "稿件",
                "原间距 / 眼宽",
                "修后估值",
                "单眼内收 px",
                "下巴点上移 px",
                "虹膜核对区 px",
                "变化 px",
                "轮廓工程",
                "表情工程",
            ],
            all_rows,
        ),
        text(
            f"以两条上睫线的内端间距除以平均眼宽。修后值按眼宽不变、左右各平移相同整数像素估算。刘海遮挡和端点估计都会影响比值。18 个虹膜内部采样区合计 {total:,} 像素，按位移对回后色值一致。此项只保证样本区笔触，眼白和睫毛边缘另外看。"
        ),
        text(
            f"另用每只眼睛中心的小矩形在整张修订稿上重新搜寻，18 块全部在预计的位置找到，共 {samples['rectangle']:,} 像素，和上面的椭圆区有重叠。独立重估上眼睑中心间距，九份都变近。下巴点记录原轮廓转折点随变形移动的距离。"
        ),
        text(
            f"再查上睫线附近的 {samples['lash']['samples']:,} 个深色像素，{samples['lash']['exact']:,} 个按同样的距离移动后颜色不变。有 {samples['lash']['above_8']} 个相差超过 8 级，全部在外眼尾的一段。这里也可能采到遮眼的头发。核验只覆盖修形前后两张睁眼底稿，后续表情和取色另计。"
        ),
        text(
            "候选的眼型并不相同。我把这一批的目标放在约 0.7 倍眼宽附近，限制单眼移动量，个别留宽。这个数值是本轮的美术试探，不作其他角色的验收线。"
        ),
        files(
            {
                "眼睛与下巴复查": eye_proof,
                "九张修订前后并排": CLIPS / "eyes.png",
                "九张的眼距与表情": CLIPS / "all.png",
                "各稿裁切窗口": CLIPS / "windows.json",
                "本轮记录": NEW / "project.json",
                "形状估计": "exploration/jaw-01/report.json",
                "眼距初试": "exploration/eye-room-01/results.json",
            }
        ),
    )


def adjustment():
    f = CLIPS / EXAMPLE
    bad = CLIPS / "A2-Q2-3141"
    note = read(NEW / "A2-Q2-3141/cast.json")["mouth"]
    return [
        head(
            "作者提醒后，先校正眼距和两颊",
            "作者在看到早稿后指出脸宽、眼距和闭眼不自然。以下九份新母稿记一次方向纠正。没有新增手标点。扶正和发卡修复在这次调整之前。",
        ),
        files(
            {
                "打开离线试演页": PAGE,
                "五张工作稿 · 初版": "intermission/five/five.html",
                "五张工作稿 · 更新": "showcase/five/five.html",
                "修订总对照": CLIPS / "comparison.png",
            }
        ),
        pair(
            slider("AH09　修订前", "修订后", f / "before.png", f / "listen.png"),
            slider("AH03　修订前", "修订后", CLIPS / FORMAL / "before.png", CLIPS / FORMAL / "listen.png"),
        ),
        text(
            "我把两眼连同虹膜和高光分别向内平移，让眼周空出来的部分接回原有笔触。再收两颊、稍微提起下巴。下颌只在新母稿上改一次，之后的表情从同一张修订稿出发。AH09 更接近草图里的小个子，正面仍少了原来歪着头、抓着头发的局促感。"
        ),
        face_numbers(),
        detail(
            "只缩脸、只动下巴有什么区别",
            grid(
                "face-study",
                [
                    card(f / "before.png", "调整前"),
                    card(f / "gap.png", "试收眼距"),
                    card(f / "narrow.png", "同一眼距试验 · 收脸颊"),
                    card(f / "short.png", "同一眼距试验 · 提下巴"),
                    card(f / "max.png", "加重修形 · 下巴容易变平"),
                    card(f / "listen.png", "修订底稿"),
                ],
                3,
            ),
            text(
                "中间四张是参数试片，分别查看变化方向。最后一张还修过发丝交界、轮廓和眼周。只加大眼距之外的脸宽修正，很容易把下半张脸挤成尖角。"
            ),
        ),
        head("闭眼有几种不同的意思"),
        grid(
            "which-lid",
            [
                card(
                    f / (name + ".png"),
                    title,
                    baseline=f / "listen.png",
                    views={"放回全图": NEW / EXAMPLE / (name + ".png")},
                )
                for name, title in [
                    ("listen", "听着"),
                    ("blink", "短暂轻闭"),
                    ("air", "轻轻换气"),
                    ("relief", "松开眉头"),
                    ("rest", "闭目浅笑"),
                    ("warm", "笑弯了眼"),
                ]
            ],
            3,
        ),
        text(
            "短暂闭眼的睫线略向下沉，笑时眼尾和脸颊一起抬。参考了已有的闭眼案例怎样处理眼尾和弧线，颜色与笔触从各自底稿提取。AH09 的笑比松气更清楚。眼睑放低的几张仍有困倦和担心两种读法。"
        ),
        detail(
            "稳定地画错 · 嘴巴曾经跟着下巴走",
            grid(
                "wrong-mouth",
                [
                    card(bad / "listen.png", "AH07　修订底稿"),
                    card(bad / "error.png", "错误 · 嘴型落在下巴"),
                    card(bad / "reply.png", "改用旧嘴的位置随脸移动"),
                ],
            ),
            text(
                f"AH07 换脸型后重新找嘴，暗色的下巴线得分更高，两个估计差了 {note['deviation_px']:.2f} 像素。同一错误传给四个嘴型。现在先把母稿上的嘴随轮廓一起映射，另一次定位只拿来核对。"
            ),
            files(
                {
                    "错误定位与四个嘴型": "exploration/speech-01/Q2.png",
                    "修订后定位": "exploration/speech-02/Q2.png",
                    "AH07 记录": NEW / "A2-Q2-3141/cast.json",
                }
            ),
        ),
    ]


def trial():
    p = read(VERIFY / "proof.json")
    q = read(NEW / "project.json")
    return [
        head(
            "把临时改好的画，变成下次还能打开的工程",
            "以下是同一演出放进两种画法的结果。上排从听到垂眼，下排从短暂闭眼到笑。",
        ),
        pair(
            big(CLIPS / (EXAMPLE + "-six.png"), "AH09　修订示例"),
            big(CLIPS / (FORMAL + "-six.png"), "AH03　正式试验母稿的后续修订"),
        ),
        stats(
            (str(p["loaded"]), "从分层文件重建，逐像素相同"),
            (str(p["blocked"]), "错误组合或错底稿被拒绝"),
            (str(p["combinations"]), "额外重组检查"),
            (f"{p['median_s'] * 1000:.1f} ms", "单次重开与合成中位数"),
        ),
        text(
            f"这轮用时 {q['duration_s']:.1f} 秒构建九份修订工程，不含前面的调试、参考阅读和制图时间。每份用同一个母稿重组十二个预设，另测读出声和停顿两种搭配。划定的前景发丝、下巴和发卡保护区内没有变动。保护区来自估计，可能漏掉细线。"
        ),
        grid(
            "combinations",
            [
                card(NEW / EXAMPLE / "last.png", "原预设 · 看到页尾"),
                card(
                    VERIFY / (EXAMPLE + "-read_aloud.png"),
                    "重组 · 保留页尾视线加说话嘴型",
                    baseline=NEW / EXAMPLE / "last.png",
                ),
                card(
                    VERIFY / (EXAMPLE + "-pause.png"),
                    "重组 · 闭眼停顿",
                    baseline=NEW / EXAMPLE / "listen.png",
                ),
            ],
        ),
        call(
            "可以复用确定部件，还不能保证她演对了",
            "试演页把眼周和嘴部导出为不重叠的局部图层。9 × 8 × 5 的 360 次浏览器合成逐像素核过，包含不协调的组合。它们共用九份工作稿。没有另画 360 张原画，也没有证明能换镜头或长出一个新姿势。",
        ),
        files(
            {
                "试演 · 可另存全图": PAGE,
                "试演页像素核对": PAGE_CHECK,
                "重载与冲突": VERIFY / "proof.json",
                "独立重放脚本": NEW / "replay.py",
                "九份制作清单": NEW / "project.json",
                "AH09 脸型": NEW / EXAMPLE / "proportion.ora",
                "AH09 表情": NEW / EXAMPLE / "acting.ora",
            }
        ),
    ]


def palette_proof():
    x = WORK / "exploration"
    palette = x / "colours-01"
    report = read(palette / "report.json")
    qa = read(WORK / "exports/proof-01/summary.json")
    opt = palette / EXAMPLE
    solid = palette / FORMAL
    measures = []
    for k, name in (("open_eyes", "看向对面"), ("page_eyes", "扫读三个位置")):
        m = report[k]
        measures.append(
            [
                name,
                str(m["n"]),
                f"{m['before']:.2f}",
                f"{m['after']:.2f}",
                str(m["closer"]),
                str(m["protected"]),
            ]
        )
    groups = []
    for key, entry in by_tag(answers("A2")):
        d = palette / key
        groups.append(
            card(
                d / "colours.png",
                entry["label"] + " · 默认只取眼色",
                baseline=NEW / key / "listen.png",
                views={
                    "全开": d / "all.png",
                    "去眼色": d / "cloth.png",
                    "垂眼": d / "down.png",
                    "微笑": d / "warm.png",
                    "头发与布料分区": d / "roles.png",
                },
                links={"取色分层": d / "colours.ora", "记录": d / "project.json"},
            )
        )
    return [
        head(
            "眼色能跟着视线走吗", "表情和脸型冻结后，另取斜脸分层稿的颜色分布。只转颜色，不搬眼睛的形状。"
        ),
        grid(
            "tint-one",
            [
                card(NEW / EXAMPLE / "listen.png", "修订稿原色"),
                card(opt / "colours.png", "只转眼色"),
                card(opt / "all.png", "再试发色、头饰和领口"),
            ],
        ),
        pair(
            slider("AH03 · 修订稿", "取眼色", NEW / FORMAL / "listen.png", solid / "colours.png"),
            slider("AH09 · 修订稿", "取眼色", NEW / EXAMPLE / "listen.png", opt / "colours.png"),
        ),
        detail(
            "取色前后 · 睁眼、垂眼和闭眼",
            big(opt / "sequence.png", "AH09 · 每两格是一对，先原色再取色"),
            big(solid / "sequence.png", "AH03 · 闭眼时自动撤下眼色层"),
            table(["情况", "眼区计数", "原色差", "取色后", "更近", "高光改动 px"], measures),
            text(
                "每只眼在同一批像素上测中位色，与原角度虹膜的中间调比较。表中是 CIELAB 的 a、b 平面距离中位数，忽略明度。高光按原图灰度至少 244 认定。这个检查用的是取色时就知道的目标，不能证明人物更像。"
            ),
            text(
                "第一版顺着估计的虹膜位置着色，垂眼后下缘还留着旧色。第二版从眼睑图层找可见窗口，在原有视线位移附近对齐虹膜纹理和高光。"
            ),
            big(x / "pigments-01" / (EXAMPLE + ".png"), "初版 · 垂眼后绿色只覆盖了一部分"),
            big(x / "pigments-02" / (EXAMPLE + ".png"), "复核开口后的版本"),
            files({"原稿调色板": palette / "palette.json", "用色统计": palette / "report.json"}),
        ),
        detail(
            "发梢、袖口和蝴蝶结会认错 · 九份档案",
            text(
                "下方三排中，红色代表头发，绿色是头饰，蓝色是深色领口。第一版把两条垂下来的浅蓝缎带也归入领口。第二版缩小领口范围，却又让米白袖子变成了发束。第三版要求能沿较宽的发束连到头顶。"
            ),
            *[
                big(x / ("bands-0" + str(i)) / "A2-Q2-2718.png", f"第 {i} 版　原稿、分区、完整取色")
                for i in range(1, 4)
            ],
            text(
                "有些发梢也因此失去颜色，其他候选仍有发饰形状不对和误分。文件默认只开眼色，另外三层按需开启。按住 P 对回这次修过脸型的底稿。"
            ),
            grid("colour-book", groups, 3),
        ),
        head("把分层稿单独拿走"),
        files(
            {
                "晴汐离线工程包 · ZIP": "exports/kit-01/qingxi.zip",
                "使用方法": "exports/kit-01/README.md",
                "临时目录重放": "exports/proof-01/summary.json",
                "逐项散列": "exports/proof-01/trial.json",
            }
        ),
        stats(
            (str(qa["checked"]), "已有结果逐像素复现"),
            (str(qa["reassembled"]), "眼神与嘴型组合运行"),
            (str(qa["rejected"]), "冲突或文件异常被拦截"),
            (str(qa["restored"]), "底稿回到原状态"),
        ),
        text(
            "压缩包解到新目录后，另起进程只读文件清单与十份 ORA。九个正脸各十二个状态，每个检查原色、只取眼色和全开三种，另加原角度九个状态。组合运行数包含这些预设的部分重复。这一项只测额外搭配能否执行。页末另用平面稿重组并核对像素。"
        ),
        text(
            "解压后可用支持 OpenRaster 的绘图软件查看图层。附带脚本依赖 Python 和 Pillow，不需要模型。前一页的浏览器试演保留取色前的版本，两套都能复查。"
        ),
    ]


def revision_check():
    home = WORK / "revision-test/trial-01"
    counts = read(home / "summary.json")["counts"]
    detail_rows = read(home / "details.json")
    labels = {
        "listen": "听着",
        "first": "页首",
        "down": "垂眼",
        "last": "页尾",
        "reading_smile": "读着笑",
        "small_smile": "浅笑",
        "relief": "松口气",
    }
    values = {k: v["names"] for k, v in detail_rows["AH09"]["cues"].items()}
    count = counts["names"]
    mapping = {"exact": "配置相同", "unknown": "旧层名已不存在", "incomplete": "名字仍在，少了一层"}
    change = values["down"]["witness_px"]
    checks = []
    for k, name in labels.items():
        old = detail_rows["AH09"]["cues"][k]["start"]["used"]
        new = detail_rows["AH09"]["cues"][k]["shape"]["used"]
        checks.append(
            [name, " + ".join(old) or "底稿", " + ".join(new) or "底稿", mapping[values[k]["category"]]]
        )
    check(
        counts["common"] == 63 and not counts["cached"] and counts["witnesses"] == count["incomplete"],
        "Revisit evaluation",
    )
    sequence = ["down", "reading_smile", "relief"]
    cards = []
    for folder, title in [(FIRST, "提醒前"), (NEW, "修订后")]:
        for k in sequence:
            cards.append(
                card(
                    folder / EXAMPLE / (k + ".png"),
                    title + " · " + labels[k],
                    baseline=FIRST / EXAMPLE / (k + ".png") if folder == NEW else None,
                )
            )
    return [
        head(
            "底稿改过，旧指令会把旧脸带回来吗",
            "封存后在九张候选上各重放七个已有状态。这里只检验存档能否跟上修订。旧版、新脸和取眼色版都已经有对应的表演。",
        ),
        grid("revisions-across", cards, 3),
        call(
            "同一个图层名，在新版里少做了一步",
            f"AH09 垂眼时，旧版只打开朝向页中的眼神。新版还要打开眼睑下方的底层。沿用同名开关不会报缺件，却至少有 {change:,} 个像素无法复现修订稿。早稿里的浅笑和松气还共用一张嘴，后来已拆成两张。",
        ),
        stats(
            (f"{count['exact']} / 63", "只搬图层开关，恰好相同"),
            (f"{count['unknown']} / 63", "旧名字已找不到"),
            (f"{count['incomplete']} / 63", "名字仍在但会漏层"),
            (f"{counts['rollbacks']} / 63", "按动作重放并返回旧稿"),
        ),
        detail(
            "AH09 的新旧动作表与核验方法",
            table(["状态", "旧版图层", "修订版图层", "照搬旧开关"], checks),
            text(
                "旧版里直接存下的整张图，没有一张与修订后对应的整图相同。只按图层名查找，九份“听着”都没有额外开关，三种看书方向在九张脸上全部漏掉眼睑底层。这里没有再画错误组合，只数那些保留层完全透明、修订目标又与底稿不同的位置，给出确定会错的像素下限。"
            ),
            text(
                f"先验明是哪张候选、哪一版底稿和哪份工程，再按已登记的动作名调用那一版自己的图层。旧稿、修订、取色、退回旧稿，共 {counts['checks']} 次合成全都与相应存档相同。取色又改变了其中 {counts['sublayers']} 个睁眼状态。"
            ),
            text(
                f"拒绝了 {counts['rejections']} 次不兼容调用，含 {counts['backwards']} 次旧版不具备的新动作。数字包含相同规则对九份工程的重复检查。没有自动生成缺失表情，也没验证同名表情的情绪永远相同。"
            ),
            files(
                {
                    "追加试验约定": "revision-test/contract/protocol.json",
                    "逐候选逐状态": home / "details.json",
                    "汇总": home / "summary.json",
                    "重放程序": home / "verification.py",
                }
            ),
        ),
    ]


def slot_check():
    root = WORK / "revision-test"
    revised = read(root / "anchor-check-01/result.json")
    poses = revised["counts"]
    old = read(root / "anchor-transfer-01/report.json")["counts"]
    camera = read(root / "anchor-camera-01/report.json")["counts"]
    table1 = []
    for title, arm in [
        ("逐张从眼部推算", "original"),
        ("只存第一次的推算位置", "cache_original"),
        ("逐张先找两侧下颌", "bracket"),
        ("只存第一次的下颌辅助位置", "cache_bracket"),
        ("按工程中的坐标搬运", "carried"),
    ]:
        q = poses["full"][arm]
        table1.append(
            [
                title,
                *(str(q[k]) for k in ("within_2", "within_4", "over_8", "missed")),
                f"{q['max']:.3f}",
                str(len(q["all_within_4"])) + " / 9",
            ]
        )
    shifts = []
    for view, title in [("front", "正面"), ("desk", "写字")]:
        for width in [300, 450, 1024]:
            k = camera[view + str(width)]["summary"]["bracket"]
            shifts.append([title, str(width), *(str(k[f]) for f in ("within_4", "over_8", "missed"))])
    earlier = old["previous"]["original"]["over_8"]
    return detail(
        "只给一张平面图，能重新找到嘴的位置吗",
        text(
            "把修订后的九张头稿各取十二个表情，打乱后只给另一个本机进程无文件名的 RGB 数组。输出锁定后，再打开相应的四个嘴型层，用它们的不透明度重心定位画室原先要改的地方。这里量的是操作坐标的距离。"
        ),
        table(
            ["在 108 个画面上", "≤ 2 px", "≤ 4 px", "> 8 px", "没找到", "最大偏移", "全组 ≤ 4 px"], table1
        ),
        text(
            "九个脸部位置共用一个角色，嘴型与底稿合计只有 45 组。工程自带坐标这一行只检查自己的记录能否对上。平面组把第一次定位存好也能接着用。这一点用坐标缓存即可做到。"
        ),
        text(
            f"不再改程序，换回九张原始正脸，两种方法都落在两像素内。早期的七个表情再测共 63 格，旧办法偏离八像素以上有 {earlier} 格，先找下颌的办法全部在两像素内。旧嘴层用过旧检测器，原稿对照对它有利。四张没有脸的纸签、书本图中，旧办法认出一张假嘴，新办法没有。"
        ),
        head("换到桃子的机位就暴露了问题"),
        table(["机位", "送检边长", "≤ 4 px", "> 8 px", "没找到"], shifts),
        text(
            "每行是同一机位的原图与四张改眼神的稿子。居中后按三种尺寸交给同一个程序，距离换回原裁切的 300 像素坐标。写字机位的 15 次检查里，十次没找到，五次跑偏。最远的落在眼睛附近。"
        ),
        text(
            "桃子对照的是原工程自动分出的嘴部中心。写字原稿里它本身就含四个下颌像素。这里揭示的是定位不稳定，不能当成精确的人体标注。"
        ),
        files(
            {
                "先存的检查条件": root / "anchor-contract/protocol.json",
                "原始读数": root / "anchor-rgb-01/predictions.jsonl",
                "定位程序": root / "anchor-rgb-01/anchor_probe.py",
                "修订后": root / "anchor-check-01/result.json",
                "改脸前": root / "anchor-transfer-01/report.json",
                "桃子逐次结果": root / "anchor-camera-01/rows.json",
                "查看四个误分的点": root / "inspect-01/inspect.html",
            }
        ),
    )


def distance():
    base = WORK / "revision-test/scale-01"
    report = read(base / "summary.json")
    rows = read(base / "rows.json")
    first = [
        "revised/AH09/listen/small_smile",
        "revised/AH09/listen/warm",
        "revised/AH09/listen/down",
        "revised/AH09/air/relief",
        "revised/AH09/rest/warm",
        "revised/AH03/listen/down",
        "angle/watch",
        "formal/G06",
        "formal/T05",
        "study/glance/mid",
        "study/think/mid",
    ]

    def make(code):
        row = rows[code]
        return dict(
            id=code,
            title=row["title"],
            a=href(row["a"]),
            b=href(row["b"]),
            series={
                m: [[q["g8"], q["g16"], q["g32"], q["maximum"]] for q in row[m].values()]
                for m in ("area", "lanczos")
            },
        )

    grouped = sorted(rows, key=lambda k: (0, first.index(k)) if k in first else (1, k))
    board = dict(
        type="distance", heights=report["heights"], items=[make(k) for k in grouped], favourites=len(first)
    )
    counts = []
    for label, k in [
        ("听着 → 嘴角微扬", "listen-small_smile"),
        ("听着 → 垂眼", "listen-down"),
        ("听着 → 笑弯眼", "listen-warm"),
        ("轻轻换气 → 松气", "air-relief"),
        ("闭眼浅笑 → 笑弯眼", "rest-warm"),
    ]:
        group = report["groups"][k]["area"]
        counts.append([label, *[str(int(group[str(h)]["g16"]["median"])) for h in report["heights"]]])
    return [
        head(
            "缩回对话里的大小，还看得懂吗",
            "把整张画缩到同一高度，试着在原位切换前后两张。先看只动嘴角的浅笑，再换成眼睛也跟着笑的版本。",
        ),
        board,
        detail(
            "九份正脸在五个尺寸下，各有多少像素明显改变",
            table(["前后两张", *[str(h) + " px" for h in report["heights"]]], counts),
            text(
                "整张画做面积平均，统计至少一个颜色通道相差 16 级及以上的像素。表里取九张正脸的中位数。高度是给这次试看的假设，没接入实际游戏。浏览器自行缩放，像素不一定与计算完全相同。"
            ),
            text(
                "96 像素高时，九份里有五份微笑的变化无一像素达到 16 级，换气与松气之间有七份如此。即使数到零也可能还有细微差异。数字不能判断表演是否动人，更不能把动作幅度大当成演得准。"
            ),
            text(
                "小画面里，建议让视线或眼睑承接关键转折，把细小口型留给近景。两次微弱变化若没法区分，就别让读者全靠它们理解故事。"
            ),
            files(
                {
                    "179 对逐档数据": base / "rows.json",
                    "九份汇总": base / "summary.json",
                    "计算方法": base / "procedure.py",
                }
            ),
        ),
    ]


def transfer():
    check(read(WORK / "transfer/parent/receipt.json")["name"] == FORMAL, "Incorrect formal parent")
    return section(
        "transfer",
        "04    /    RETURN",
        "如果下一句话，落在晴汐身上",
        "同一张陌生的正脸底稿，接两个独立指令。注意第二次画她的时候，刘海、颊线和下巴有没有跟着换人。",
        *initial(),
        *reveal(
            *adjustment(),
            *trial(),
            *palette_proof(),
            *revision_check(),
            slot_check(),
            *distance(),
            *controls(),
        ),
    )
