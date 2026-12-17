"""Supplemental checks for conditioning, source geometry and abstention."""

from .display import files, big, text, stats, grid, card, pair, detail, table, raw, pct
from .session import WORK, read


def geometry():
    r = read(WORK / "registration/report.json")
    z = r["fit"]
    docs = WORK / "guides/partial"
    inputs = [("部分正稿", "base"), ("可改范围", "mask"), ("分区", "regions"), ("深度", "depth")]
    return detail(
        "Q1 和 Q2 共用的底稿里，原画还剩什么",
        grid("structure", [card(docs / (k + ".png"), t) for t, k in inputs], 4),
        grid(
            "fragments",
            [
                card("registration/triangles.png", "三角片筛选"),
                card("registration/transferable.png", "通过形变筛选的区域"),
                card("registration/fragments.png", "实际带入的原线残片"),
            ],
        ),
        stats(
            (f"{z['roll']:.1f}°", "两眼连线斜度"),
            (str(z["selected_yaw"]) + "°", "假设中最合适的转角"),
            (f"{r['admitted']} / {len(r['triangles'])}", "可搬运三角片"),
            (pct(r["writable_fraction"]), "有非零去噪权重的面积"),
        ),
        table(
            ["转角假设", "重投影误差", "伸缩惩罚项", "目标值"],
            [
                [str(t["yaw"]) + "°", *[f"{t[k]:.4f}" for k in ("error", "strain", "loss")]]
                for t in z["hypotheses"]
            ],
        ),
        text(
            f"俯仰无法从单图可靠确定，暂按 0°。发量、头壳和服装的大形含人工设定的程序先验。实际带入的原墨中，透明度权重大于 0.20 的仅 {r['surviving_px']:,} 像素。两眼都允许重解，远眼留给模型。"
            "体块和深度本身不传达眼睑的转折或嘴角力度。误差小只能说明能重投影到已知点。"
        ),
        files(
            {
                "三角片与误差": "registration/report.json",
                "配准程序": "registration/source.py",
                "同源引导": "guides/partial/guide.json",
            }
        ),
    )


def abstain():
    home = WORK / "counterexamples"
    stats0 = read(home / "results.json")
    return detail(
        "如果素材缺了眼睛，能否阻止错误沉淀",
        grid(
            "reconstruction",
            [
                card(home / "inputs/first.png", "A · 缺整组眉眼"),
                card(home / "inputs/different.png", "B · 缺另一区域"),
                card(home / "restored/different.png", "A + B　互补后"),
                card(home / "inputs/same.png", "C · 也缺眉眼"),
                card(home / "restored/same.png", "A + C　保留未知"),
            ],
            3,
        ),
        text(
            f"同坐标的两份受损稿有互补信息时，恢复后差 {stats0['different']['diff']} 像素。两份都缺同一处时，留下 {stats0['same']['unknown']:,} 个未知像素，禁止当作完整稿。这一步没有画出新内容。"
        ),
        grid(
            "side-test",
            [
                card(home / "side" / (k + ".png"), caption)
                for k, caption in [
                    ("present", "正确侧"),
                    ("wrong", "错侧"),
                    ("duplicate", "两枚"),
                    ("occluded", "合理遮挡"),
                    ("unknown", "证据不足"),
                ]
            ],
            3,
        ),
        text(
            "这里用已知部件蒙版模拟错误。能分开五种情况，只证明在身份和遮挡关系已经提供时，保存规则可以拦错。真实生成图里的金线究竟是发饰还是高光，仍要另查。"
        ),
        files(
            {
                "故障报告": home / "results.json",
                "恢复程序": home / "restored/procedure.py",
                "非对称方向与蒙版检查": "recipes/calibration.json",
            }
        ),
    )


def probes():
    paper = read(WORK / "probe-result.json")
    vision = read(WORK / "vision.json")
    left, right = [paper["items"][d]["position"]["x"] for d in ("left", "right")]
    return detail(
        "控制信号究竟传进去了没有",
        pair(big(raw("P-left-1729"), "纸签应在 x = 320"), big(raw("P-right-1729"), "纸签应在 x = 704")),
        stats(
            (f"{left:.1f}", "左目标实测 x"),
            (f"{right:.1f}", "右目标实测 x"),
            (f"{paper['delta_x']:.1f} px", "同种子横移"),
            ("0", "两次潜变量允许区外差异"),
        ),
        text(
            "固定参考、提示、输入、宽蒙版、种子和去噪量，移动分区与深度。直接从模型解码图定位纸签。通过条件为横移至少 192 像素，两个位置各自距目标不超过 128 像素。"
        ),
        text(
            f"相同文字下，视觉输入让编码长度从 {vision['shapes']['paper_text'][1]} 增至 {vision['shapes']['paper'][1]}。重复同一图的均方根差为 {vision['repeat_rms']:.1f}，更换图像后为 {vision['contrast_rms']:.4f}。"
            "这说明图像会改变编码，分区与深度也能移动物件。对角色的保真能力仍由正脸与表情对照回答。"
        ),
        files(
            {
                "纸签定位": "probe-result.json",
                "视觉编码": "vision.json",
                "四次后估算": "four-samples.json",
                "校准与负例": "recipes/calibration.json",
                "原始图板": "review-cache/position.png",
            }
        ),
    )
