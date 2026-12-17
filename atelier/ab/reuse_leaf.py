"""Same-camera controls for already available flat exposures."""

from .display import call, card, detail, files, grid, head, stats, table, text
from .session import WORK, read, check


def pair_summary(base):
    report = read(base / "pair-check-01/report.json")
    checks = report["counts"]["all"]
    a = checks["held"]
    b = checks["removed"]
    check(
        a["n"] == a["results"]["room"]["exact"] == 255 and a["known_pixels"] == 0,
        "Unexpected flat pair coverage",
    )
    check(
        b["n"] == 117 and b["missing_factor"] == 64 and b["results"]["room"]["exact"] == 53,
        "Missing factor coverage",
    )
    table_rows = []
    for key, name in (
        ("path", "沿已知组合加减"),
        ("tight", "只换改过嘴型的像素"),
        ("room", "给嘴型四周多留空隙"),
    ):
        values = a["results"][key]
        table_rows.append(
            [name, *[str(values.get(field, 0)) for field in ("exact", "mismatch", "unknown")]]
        )
    return [
        stats(
            ("117", "交给平面组的状态"),
            ("255 / 255", "其余组合与原工程完全相同"),
            ("53 / 117", "依次抽走一张后复原"),
            ("64 / 117", "缺眼神或嘴型，无法还原"),
        ),
        text(
            "把十份工程分开考。每份正脸只给十二张已对齐的平面画，原角度给九张，另外给眼神和嘴型编号。独立进程收不到图层、坐标和答案，只返回像素指纹。原角度还有 3 种组合，九张正脸一共还剩 252 种。没有一种和给过的画面完全重复。"
        ),
        detail(
            "为什么仅凭几张平面画，也能搭出其余组合",
            table(["平面重组办法", "完全相同", "有误差", "信息不足"], table_rows),
            text(
                "先找一对眼神相同、嘴型不同的成图。把所有这种对照里的嘴部变化圈在一起，取外接矩形，四边再各加长边的四分之一。组合时保留目标眼神所在的那幅画，只从另一幅取这个口部方框。试验前先定好范围算法。只取已经变过的像素，会漏掉新嘴型的边缘。"
            ),
            text(
                "另一种算法顺着共同部件相加相减，就像上面的四格。遇到没有共同部件的组合，只能报缺测。压缩包默认给正脸叠上了眼色，这轮 255 个组合按该版本计算。上面展示的则是另行核过的取色前四格。"
            ),
            text(
                "逐次抽走一张已知画再测，仍有全部所需部件的 53 次都能复原。缺掉唯一眼神或嘴型的 64 次全部报未知。这里没有发明新的眼神，组合数量也不代表独立人物数。所有平面输入都继承了先前建工程、画表情和对齐的成本。"
            ),
            files(
                {
                    "试前约定": base / "pair-contract/protocol.json",
                    "逐项结果": base / "pair-check-01/details.json",
                    "重组汇总": base / "pair-check-01/report.json",
                    "四格核对": base / "rectangle-01/results.json",
                }
            ),
        ),
    ]


def revised(base):
    s = read(base / "move-check-01/report.json")["counts"]
    a = s["face"]["all"]
    b = s["iris"]["all"]
    check(
        a["move_copy"]["exact"] == 0 and a["move_copy"]["lock_fail"] == 33 and b["copy"]["exact"] == 62,
        "Different crop transfer",
    )
    rows = []
    for key, method in [
        ("copy", "原地覆盖"),
        ("add", "原地加色差"),
        ("move_copy", "对位后覆盖"),
        ("move_add", "对位后加色差"),
    ]:
        q = a[key]
        r = b[key]
        rows.append(
            [
                method,
                str(q["exact"]),
                str(q["better"]),
                f"{q['median_ratio']:.1%}",
                str(q["lock_fail"]),
                str(r["exact"]),
            ]
        )
    return [
        call(
            "换过底稿，同一个办法还管用吗",
            "我只给旧版表情、旧底稿和新版无表情底稿。先让程序在新脸上找位置，存下位置再对照新版表情。移过位置再贴的 54 次里，有 45 次比什么都不做更接近新版，但零次完全相同，33 次碰到这版指定要保护的区域。",
        ),
        detail(
            "改脸和只改眼色，难度差在哪",
            table(
                [
                    "处理旧表情",
                    "改脸后全对 / 54",
                    "误差下降 / 54",
                    "相对误差中位数",
                    "触及保护区 / 54",
                    "改眼色后全对 / 99",
                ],
                rows,
            ),
            text(
                "每张旧表情和原底稿逐点比较，找出变动部分。可直接贴回旧像素，也可把颜色增减量加到新底稿上。对位组先在两张底稿中用相邻纹理找位置。相对误差以保留新底稿不做表情为 100%，逐像素取最大通道差再求和。保护区取新版工程登记的头发、下颌和发卡区域。"
            ),
            text(
                "改脸共九个候选，每份六个旧动作。九次轻微浅笑在对位覆盖后，离新版目标都比保持新底稿更远。这次同时改了眼距、下颌和表情画法，不能把差异归在单个部位，也不能把像素误差直接换算成好坏。"
            ),
            text(
                "只改眼色共九份，每份十一个动作。直接覆盖完全对上 62 次。涉及转动眼球的 36 次都没有把新颜色带齐。还有一张 AH04 的眨眼只错了一个像素的一级色值，严格核对仍算有差异。"
            ),
            text(
                "保存已有成图的场合，可以先用平面对照。改过脸或材料后，旧差分别自动盖回去。当前工程通过重新制作新版部件、逐项校验，再按同一动作调取，才恢复了已存动作。这里还没证明能从一张新脸独立画出那些表情。"
            ),
            files(
                {
                    "试前约定": base / "move-contract/protocol.json",
                    "每次对位": base / "move-raw-01/receipt.json",
                    "每张误差": base / "move-check-01/details.json",
                    "分动作统计": base / "move-check-01/report.json",
                }
            ),
        ),
    ]


def controls():
    base = WORK / "revision-test"
    records = read(base / "rectangle-01/results.json")["rows"]
    r = records["AH09"]
    k = r["key"]
    current = WORK / "exploration/cast-01" / k
    prior = WORK / "exploration/second-take" / k
    check(
        all(x[n]["wrong"] == x[n]["overlap"] == 0 for x in records.values() for n in ("early", "now")),
        "Changed four-way control",
    )
    options = []
    for name, title, description in (
        ("listen", "一　听着", "第一张不动，记住眼睛和嘴。"),
        ("down", "二　垂眼", "只改眼神。"),
        ("small_smile", "三　浅笑", "只改嘴型。"),
        ("reading_smile", "四　读着笑", "前两处变化加在一起，和存下的第四张完全相同。"),
    ):
        options.append(
            card(
                current / (name + ".png"),
                title,
                review=description,
                views={"改脸前": prior / (name + ".png")},
                baseline={"成稿": current / "listen.png", "改脸前": prior / "listen.png"}
                if name != "listen"
                else None,
            )
        )
    return [
        head(
            "只存平面图，能不能凑出第四张",
            "看 AH09 的同一版脸。拿掉第四张，前三张还剩下足够的信息吗？按住 P 对回各自的底稿。",
        ),
        grid("reuse-flat-rectangle", options, 4),
        text(
            f"改脸后的 AH09，垂眼改变 {r['now']['eye']:,} 个像素，浅笑改变 {r['now']['mouth']:,} 个，互不重叠。点「改脸前」再看。新旧两版各九张脸，这个办法每次都能复原第四张。一旦把旧嘴的变化原样加在新垂眼图上，光这一例就错了 {r['prior_mouth']['wrong']:,} 个像素。"
        ),
        *pair_summary(base),
        *revised(base),
    ]
