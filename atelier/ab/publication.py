"""Assemble the review from the existing ledger, images and committed reads."""

import argparse
from datetime import datetime
from .display import (
    big,
    call,
    card,
    detail,
    files,
    grid,
    head,
    hidden,
    listing,
    link,
    mm,
    reveal,
    save_bundle,
    stats,
    table,
    text,
)
from .session import WORK, T0, source, read, check
from .ledger import finished
from .blind import reveal as answers
from .acting_leaf import performance
from .cue_leaf import transfer, FORMAL, EXAMPLE, CLIPS, NEW, PAGE
from .faces_leaf import portrait, portrait_card
from .leaves import angle, maquette
from .mechanisms import probes
from .prop_leaf import prop


def opening():
    chosen = read(WORK / "verdict/screening.json")["a"]["chosen"]
    check(chosen == FORMAL, "Primary selection changed")
    versions = answers("A2")
    options = [
        card(
            source("clean"),
            "输入 · 斜脸草图",
            blind="原稿",
            ratio="1",
            review="只取草图及已封存的分线。金夹在转正后应落在画面右侧。",
        )
    ]
    for key in (EXAMPLE, chosen, "A2-Q2-2718"):
        options.append(portrait_card(key, versions[key]))
    return [
        grid("entrance", options, 4, eager=True),
        *hidden(
            text(
                "点图看大图。用方向键切换，带对照的画面可按住 P 看底稿。看完点「揭晓」，查看修订稿、试演、原始输出与失败原因。"
            )
        ),
    ]


def summary():
    return [
        call(
            "能复用部件，整套晴汐还交不出来",
            "正式试验中，只有直接画出的 AH03 值得试着续画。两路从部分正稿出发的尝试都没救回另外两个种子。桃子和晴汐的正式表情题也都没过。下列三张是对照封存后的探索。",
        ),
        files(
            {
                "五张工作稿 · 独立看图": "showcase/five/five.html",
                "五份 Krita 工程与说明 · ZIP": "native/pack-01/Atelier-five.zip",
                "试演 · 换眼神和嘴型": PAGE,
                "逐层看八份工程": "layers/read-01/layers.html",
                "四个像素的错层": "revision-test/inspect-01/inspect.html",
                "改脸前后": CLIPS / "comparison.png",
                "原角度分层稿": "exploration/matte-03/wash.ora",
                "正脸表情工程": NEW / EXAMPLE / "acting.ora",
                "离线工程包 · 分层与取色": "exports/kit-01/qingxi.zip",
            }
        ),
        grid(
            "revision-examples",
            [
                card(
                    "exploration/matte-03/wash.png",
                    "01　沿着原笔迹上色",
                    ratio="1",
                    review="保住眼神、下颌和原墨。手和头发还分得不够清楚。",
                    baseline=source("clean"),
                ),
                card(
                    NEW / EXAMPLE / "listen.png",
                    "02　修订示例 · AH09",
                    ratio="1",
                    review="这张原先没通过。后来分别调整了头部倾角、发卡、眼距和脸型。",
                    baseline="exploration/second-take/" + EXAMPLE + "/listen.png",
                ),
                card(
                    NEW / EXAMPLE / "warm.png",
                    "03　同底稿闭眼笑",
                    ratio="1",
                    review="眉眼、颊和嘴共同变化。头发和下巴不跟表情再画。",
                    baseline=NEW / EXAMPLE / "listen.png",
                ),
            ],
        ),
        stats(
            ("1 / 9", "初读可试续画的正脸"),
            ("0 / 4", "重画救回次数"),
            ("0 / 4", "桃子分层正式通过"),
            ("0 / 2", "晴汐分层正式通过"),
        ),
        text(
            "这里按单张试验记录。两条重画路径各三张，各有两张碰到直接生成未通过的种子，共四次机会。按独立种子计，两个失败的种子都没救回。正式通过要求动作读得清、仍是本人并符合编辑范围。所有判读来自同一位开发者。没有把作者未表态的图算成采用。"
        ),
        call(
            "要把画准和存稳分开验",
            "这次所谓局部补画，其实让模型重画了整个人物，眼部的原墨没有被硬锁。下一轮先验证真正的局部保线。分层工程保留经得起重放的开关和版本关系，每个新底稿仍要重新看脸。",
        ),
    ]


def hours():
    acct = read(WORK / "accounts/account.json")
    first = read(WORK / "first-hour/inventory.json")
    sample = acct["sample"]
    enc = acct["encode"]
    t = acct["times"]
    selected = read(WORK / "transfer/parent/receipt.json")
    check(selected["name"] == FORMAL and selected["user_adoption"] is None, "Different selected draft")
    first_parent = finished()[FORMAL]["stamp"] - T0
    initial_read = datetime.fromisoformat(read(WORK / "decisions/A2/read.json")["at"]).timestamp() - T0
    first_use = datetime.fromisoformat(selected["at"]).timestamp() - T0
    return detail(
        "第一小时交出了什么，实际等了多久",
        big("first-hour/proof.png", "首小时库存。按原始时刻截取，图板在稍后生成"),
        table(
            ["相对起点", "当时的产物", "证据边界"],
            [
                [mm(t["flat"]), "首份可分层平涂", "粗分区与填色，眼睛尚无注视点"],
                [mm(t["A1raw"]), "第一张同角度模型图", "未验收"],
                [mm(t["A1three"]), "同角度三种路径就绪", "原始、平涂、借明暗"],
                [mm(t["portrait"]), "第一张正脸直接稿", "1729，后来因截顶等问题淘汰"],
                [mm(t["screen"]), "部分正稿的第一次补画", "同一 1729，仍不够正"],
                [mm(t["first_flat_edit"]), "第一次完成桃子平面局部修改", "工程产物，动作没过"],
                [mm(t["first_package_edit"]), "第一次从桃子部件库改完", "可复用的操作，动作没过"],
                [mm(first_parent), "AH03 原始采样完成", "回看时唯一获准试续画的正脸，首小时还没有"],
                [mm(t["first_undo"]), "首次正式重组及回滚完成", "技术复现，不代表作者采用"],
                [mm(initial_read), "正脸初读记录封存", "先按匿名编号记录，再查方法和种子"],
                [mm(first_use), "AH03 进入续画试验", "此时只可供试画，尚未采用"],
                [mm(t["last_worker"]), "最后一次后端服务退出", "后续继续离线局部修订和复核"],
                ["未达成", "独立正侧背、五个可用表情与动作立绘", "本轮未触发整套扩展条件"],
            ],
        ),
        text(
            f"首小时按新加坡时间 12 月 15 日 14 时 22 分 22 秒起算。系统快照比整点晚约 {first['observer_delay_s']:.1f} 秒，按凭据中的实际完成时刻筛选，共 {len(first['samples'])} 次采样，包括两个位置探针。这个时点还没有合格成套或作者采用记录。"
        ),
        table(
            [
                "工作",
                "请求数",
                "进程组",
                "累计进程时间",
                "单次冷启动至退出中位数",
                "进程 RSS 峰值 MiB",
                "运行时机器最低可用内存 MiB",
            ],
            [
                [
                    "采样",
                    str(sample["n"]),
                    str(sample["sessions"]),
                    mm(sample["total"]),
                    f"{sample['wall']:.3f} s",
                    f"{sample['rss_mib']:.1f}",
                    f"{sample['available']:.1f}",
                ],
                [
                    "预编码",
                    str(enc["n"]),
                    str(enc["sessions"]),
                    mm(enc["total"]),
                    "共用进程",
                    f"{enc['rss_mib']:.1f}",
                    f"{enc['available']:.1f}",
                ],
            ],
        ),
        text(
            "三组预编码按进程只计一次。进程耗时可以和开发重叠，不能与总用时相加。内存和显存按采样点读数，不是全程最高值的保证。"
        ),
        files(
            {
                "首小时库存": "first-hour/inventory.json",
                "原始快照": "t60m.json",
                "每笔请求": "accounts/jobs.csv",
                "资源与分摊": "accounts/account.json",
            }
        ),
    )


def leakage():
    data = read(WORK / "boundary-review/report.json")["jobs"]
    masked = [(k, v) for k, v in data.items() if v["masked"]]
    rows = []
    for k, v in masked:
        p = v["pixel_raw_vs_codec"]
        rows.append(
            [
                k,
                str(v["latent"]["outside"]),
                f"{p['changed']:,} / {p['pixels']:,}",
                f"{p['mean']:.3f}",
                str(p["max"]),
                str(p["ge8"]),
                str(p["ge32"]),
            ]
        )
    return detail(
        "哪些东西由模型保住，哪些最后贴回",
        text(
            f"共 {len(masked)} 次蒙版采样，潜变量允许区外的最大差为零。解码以后仍有差异。下表比较同一次请求的原始解码和只做编解码的基线。最终交稿另按原尺寸 RGBA 核对允许区外的变化，两个口径分开看。"
        ),
        table(["请求", "潜变量区外差", "区外变化 / 总数", "通道最大差均值", "最大", "≥ 8", "≥ 32"], rows),
        files({"逐次统计": "boundary-review/report.json", "动作组费用与越界": "accounts/account.json"}),
    )


def layers_proof():
    home = WORK / "page-tests/check-layers-01"
    checks = read(home / "verified.json")
    values = checks["count"]
    return detail(
        "离开画室，在浏览器里能拆开多少张画",
        files(
            {
                "打开拆层页": "layers/read-01/layers.html",
                "逐项重开": home / "opened.json",
                "画布像素与错误文件测试": home / "verified.json",
            }
        ),
        stats(
            (str(values["archives"]), "工程文件"),
            (f"{values['layers']:,}", "按文件逐层检查"),
            (str(values["unique"]), "去掉相同文件"),
            (str(values["unique_default"]), "不同的默认画面"),
        ),
        text(
            f"浏览器独立读每份 ORA 的图层顺序、坐标与各层像素，不使用内嵌预览。默认合成全与存档相同。八个内置例子还逐个切换 {values['states']} 个状态，从画布读回像素。空文件、损坏的文件与伪造的文件均被拒绝。"
        ),
        text(
            "拆层页只读本轮已登记的原文件。绘图软件重存过的同一幅画，即使肉眼看不出变化，文件指纹也可能不同。另取五份工程在本机实际做了 Krita 往返。"
        ),
    )


def native_proof():
    base = WORK / "native/studio-01"
    source = read(base / "verified.json")
    rows = []
    for key, title in [
        ("01-wash", "原角度上色"),
        ("02-front", "AH09 · 眼色"),
        ("03-acting", "AH09 · 表情"),
        ("04-think", "桃子 · 思考"),
        ("05-release", "纸签 · 松手"),
    ]:
        r = source["items"][key]
        rows.append(
            [
                link(title, base / key / (key + ".kra")),
                str(r["layers"]),
                str(r["application"]["changed"]),
                str(r["nontransparent"]),
                f"{r['hidden']:,}",
                str(r["trials"]),
                link("记录", base / key / "result.json"),
            ]
        )
    return detail(
        "用 Krita 打开，再存回画室会怎样",
        files(
            {
                "打包取走五份工程与五张审阅图": "native/pack-01/Atelier-five.zip",
                "图层开关表": "native/pack-01/README.md",
                "本机导出与退出记录": base / "verified.json",
            }
        ),
        text(
            "我用本机 Krita 5.3.5 分别将五份工程的副本转为 KRA，再导出 ORA 和 PNG。下表点第一列可单独取 KRA。两张 AH09 分别保留带眼色的版本和表情原色版。"
        ),
        table(
            ["工程", "图层", "成图变化 px", "可见层内容变化 px", "透明区色值变化 px", "另验状态", "细目"],
            rows,
        ),
        text(
            "五份共 100 层。按画布原位比较，图层顺序、名称、开关、不透明度与非透明内容都相同。返回的 ORA 另外重组两份正脸各十二次和松手四次，都与已有状态相同。这里用命令行导出，再由画室开关图层。"
        ),
        text(
            "有一处不能当成无损保存。原角度的原墨层有 43,605 个、蓝线层有 122,501 个完全透明的像素在往返后隐藏色值改变。两份原始线层依然保留在包内 01-wash-exact.ora。需要严格复用原始数据时请用这份文件。"
        ),
    )


def archive(final):
    status = read(WORK / "verdict/screening.json")
    check(status["author"] is None and not status["independent"], "Check author status")
    controls = [
        head("同一标准对待每一路"),
        table(
            ["部分", "用了多少", "能判定什么"],
            [
                ["工具校验", "2 次位置探针", "视觉信号和局部分区、深度控制可达"],
                ["A1　不转头", "2 次采样，另有平涂", "保留线稿能控制轮廓，不能自动补完遮挡"],
                ["A2　正脸", "9 次，另有 3 次跳过", "同底稿加分区与深度能改变眼轴倾角，未增加可续画的种子"],
                ["B　桃子", "8 次，4 对", "动作引导有作用，分层本身的画质增益未证明"],
                ["B　晴汐", "4 次，2 对", "动作、辨识度和画风未同时通过"],
                ["B　灰纸签", "2 次，1 对", "同一位置换版本可行，单帧方向不清楚"],
                ["合计", "27 次，零技术补抽", "三次 Q3 先决条件失败，两个技术补跑位未用"],
            ],
        ),
        text(
            "全程使用现有本地 MOSS SFT INT8、1024 方图、25 步、CFG 2.5、单张单种子。Q0 和从部分正稿出发的两路的输入条件本来就不同。只把 Q1 与 Q2 的差异解释为分区与深度开关。后续所有标明探索的修订均无额外采样。"
        ),
        text(
            "执行脚本从冻结的输入读取，图像评阅先看打乱的编号，再锁定描述并揭晓。开发者见过历史参考，也负责写程序、调参和评图。此轮属于有辅助的开发验证。旧草图分线、27 个几何点和一次关于脸型的作者提醒都单独记录。零指导采用率和纠正后的采用率没有数据。"
        ),
        layers_proof(),
        native_proof(),
        hours(),
        probes(),
        leakage(),
        detail(
            "为什么有跳过、重开和两类技术失败",
            listing(
                "入场时可用内存不足的请求先暂停。思考分层组 1729 曾在启动前被拦截，再次检查恢复后执行。没有向采样器重复送图。",
                "Q2 的 1729 在写报告时遇到 NumPy 整数无法直接写 JSON。保留原采样和半成品，以普通整数存档。同一张已收回的图继续核验。",
                "首版分层导出遗漏了透明区的隐藏 RGB，另一次光影分层超过 32 层。各自修复并重开对账。早期的眼睑、手部、脸型和纸签草案也都保留。",
                "三份直接正脸供体都没被原定位器接纳。跳过的 Q3 没有用别的动作替换。画得不好也不触发技术补跑。",
            ),
            files(
                {
                    "元数据事故": "development/metadata-Q2-1729/note.json",
                    "事件流水": "events.jsonl",
                    "运行机器快照": "machine.jsonl",
                }
            ),
        ),
        head("下一轮先把保线这件事测清楚"),
        text(
            "先在不采样的情况下验证能锁哪一段原线。眼窗外的 533 点没有一个在三种角度假设下都落在直径四像素内。嘴附近的笔迹随嘴的定位点移动则相对稳定。先试能定位的一段，再查近眼、刘海和下颌。若仍没有可信段落，直接换造型来源。"
        ),
        text(
            "准备好可靠片段后，用同一模型、底稿、种子对比宽区重画和真正的局部保线，另留同预算直接稿。若仍无增益，再单独换能接收草图条件或参考编辑的模型。至少两个不同种子可续画且救回一次直接失败，再试新动作。正脸、续画和恢复都过关再做三视图与动作立绘。"
        ),
        files(
            {
                "冻结方案": "frozen/plan.md",
                "逐项清单": "frozen/plan.json",
                "模型核验": "model-check.json",
                "推理图": "recipes/locked.json",
                "匿名读图结果": "verdict/screening.json",
                "作者提醒": "feedback-01.json",
                "首小时": "first-hour/inventory.json",
                "采样和编码": "accounts/jobs.csv",
            }
        ),
    ]
    if final:
        result = read(WORK / "audit.json")
        shutdown = read(WORK / "shutdown.json")
        verify = read(WORK / "verification/pictures-01/inspection.json")["catalog"]
        check(shutdown["exit_codes"] == {"15": result["closed"]}, "Backend status not accounted for")
        check(verify["layered"] == len(result["oras"]), "Different engineering inventory")
        controls.extend(
            [
                stats(
                    (str(result["closed"]), "本次后端进程已退出"),
                    (str(len(result["oras"])), "逐层重开的工程"),
                    (str(len(result["verified"])), "复核过的目录清单"),
                    ("0", "未处理的采样位"),
                ),
                text(
                    f"从接到任务到停止运行监测共 {mm(shutdown['trial_seconds_at_marker'])}，随后另做封存与离线复核。30 份服务记录中的退出码都是 15。每次先确认请求成功、保存结果，再由监控程序终止并等待本次服务退出。没有一次触发内存保护强停。记录进程也已退出。"
                ),
                text(
                    f"目录共 {verify['pictures']:,} 份图片，其中按文件内容去重有 {verify['unique_content']:,} 份。每一幅都重新打开，按相同缩放方法核对过缩略图。中间文件与失败图都在其中。"
                ),
                files(
                    {
                        "总核验": "audit.json",
                        "图稿目录核验": "verification/pictures-01/inspection.json",
                        "自动测试": "verification/suite-03/results.json",
                        "测试明细": "verification/suite-03/00.log",
                        "代码快照": "source-code/snapshot.json",
                        "进程退出": "shutdown.json",
                        "离线校验脚本": "verify_trial.py",
                        "文字复盘": "report.md",
                    }
                ),
            ]
        )
    return [
        *hidden(text("结果和做法暂时收起。点右上角按钮即可查看对照条件、第一小时记录、全部修订与成本。")),
        *reveal(*controls),
    ]


def compose(final=False):
    return dict(
        intro="先从第一张斜脸草图认人。后三张使用同一种子，每张各花一次采样。哪一张能接着画，哪一张只是画得更齐？",
        reveal_intro="AH03 是正式试验选中的直接稿。AH09 有更完整的动作，转正与发卡露了问题。AH05 对齐得更好，头发却变了。先看这一组，再看下方保留的后续修订。",
        opening=opening(),
        verdict=summary(),
        sections=[
            angle(after=(WORK / "held/painted.jpg").exists()),
            portrait(),
            performance(),
            transfer(),
            prop(),
            maquette(),
        ],
        log=archive(final),
    )


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("--final", action="store_true")
    args = p.parse_args()
    save_bundle(compose(args.final), args.final)
