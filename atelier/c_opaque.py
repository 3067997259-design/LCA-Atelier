"""Secondary, opt-in check for a declared opaque liquid.

A match is only evidence of an edge at the projected submerged shaft.
Reflection or transparency can also explain an edge. The raw grade is immutable.
"""

import argparse
from pathlib import Path
import cv2 as cv
import numpy as np
from PIL import Image

from .common import new_run, save, seal, verify, digest
from .c_measure import evidence as folder_for
from .c_tools import native_stack, load_png
from .teaware import optical, target_data, evidence, grow, edge, reversible
from .tracer import SHAFT, BOWL, TEA, INF
from .draw3 import mask_image
from .sight import rgb
from .paper_fix import blend
from .canvas import heatmap

# A separate small region gets its own denominator. Fixed using the 1729 pair.
MIN_POINTS = 50
ALERT = 0.50
CLEAR = 0.25


def footprints(m):
    drink = m["id"] == TEA
    shaft = m["spoon_z"] < INF / 2
    exposed = (m["id"] == SHAFT) | (m["id"] == BOWL)
    sample = edge(shaft) & ~grow(~drink, 7) & ~grow(exposed, 4)
    hidden = shaft & drink
    return drink, sample, hidden


def signal(img, points):
    num = int(points.sum())
    if num < MIN_POINTS:
        return dict(count=num, aligned=None, hits=0)
    dist, _ = evidence(rgb(img))
    hits = int((dist[points] <= 3).sum())
    return dict(count=num, aligned=round(hits / num, 5), hits=hits)


def recover(a, drink, hidden, width):
    # Both fixed views are symmetric, with one spoon entering at the side.
    # Estimate the liquid from the other half of this very same cup. Avoid
    # the middle seam and expand towards the front to cover a widened bowl.
    y, x = np.where(hidden)
    columns = np.where(drink)[1]
    cx = int(round((float(columns.max()) + float(columns.min())) / 2))
    sign = 1 if np.mean(x) > cx else -1
    y0, y1 = int(y.min()), int(y.max())
    v, u = np.ogrid[: drink.shape[0], : drink.shape[1]]
    t = np.clip((v - y0) / max(1, y1 - y0), 0, 1)
    distance = (u - cx) * sign
    a0 = np.percentile((x[y < y0 + 7] - cx) * sign, 10)
    a1 = np.percentile((x[y < y0 + 7] - cx) * sign, 90)
    left = a0 - width - (a0 + 7) * t
    right = a1 + width - 12 * t
    margin = np.minimum(np.minimum(distance - left, right - distance), v - y0 + 6)
    strength = np.clip(margin / width, 0, 1)
    strength *= strength * (3 - 2 * strength)
    allowed = (strength > 0) & drink & (v <= y1 + 1)
    # Copy from the corresponding depth on the clear half. If the donor would
    # cross the rim or sample the hidden area, retain the original pixel.
    target_y, target_x = np.where(allowed)
    sep = (target_x - cx) * sign
    donor_x = np.clip(cx - sign * np.maximum(12, sep + 5), 0, drink.shape[1] - 1)
    # Use the same liquid plane a few pixels behind the near rim to avoid
    # duplicating a sliver of porcelain. Smooth only within that plane.
    donor_y = np.maximum(target_y - 3, 0)
    ok = drink[donor_y, donor_x] & ~hidden[donor_y, donor_x]
    top, bottom = int(donor_y.min()) - 20, int(donor_y.max()) + 21
    left_edge, right_edge = int(donor_x.min()) - 20, int(donor_x.max()) + 21
    region = np.s_[max(top, 0) : bottom, max(left_edge, 0) : right_edge]
    valid = (drink & ~grow(~drink, 3) & ~hidden)[region].astype(np.float32)

    def filtered(x):
        return cv.GaussianBlur(x, (0, 0), 2.25 if width <= 11 else 4.25)

    quality = filtered(valid)
    light = (
        filtered(a[region].astype(np.float32) * valid[:, :, None])
        / np.maximum(quality, 0.01)[:, :, None]
    )
    iy, ix = donor_y - max(top, 0), donor_x - max(left_edge, 0)
    ok &= quality[iy, ix] > 0.05
    amount = 0.62 if width <= 11 else 0.84
    weight = np.zeros_like(drink, dtype=np.uint8)
    weight[target_y, target_x] = np.uint8(strength[target_y, target_x] * 255 * ok + 0.5)
    fill = a.copy()
    fill[target_y, target_x] = np.uint8(
        np.clip(
            amount * light[iy, ix] + (1 - amount) * a[donor_y, donor_x] + 0.5, 0, 255
        )
    )
    return Image.fromarray(blend(a, fill, weight)), allowed


def check(image, m, *, opaque=False, protect=None, budget=2):
    if type(budget) is not int or not 0 <= budget <= 2:
        raise ValueError("Choose a budget from zero to two")
    if protect is not None and (protect.mode != "L" or protect.size != image.size):
        raise ValueError("Use a Y8 protection mask")
    drink, pts, hidden = footprints(m)
    raw = signal(image, pts)
    parent = optical(image, m)
    report = dict(
        initial=raw,
        final=raw,
        decision="review",
        reason=None,
        changed=0,
        outside=0,
        attempts=[],
        parent_pass=parent["pass_edges"],
        opaque=opaque,
    )

    def hold(why, state="review"):
        report.update(decision=state, reason=why)
        return image.copy(), Image.new("L", image.size), report

    if opaque is not True:
        return hold("opacity-not-declared", "skip")
    if set(parent["bad"]) - {"buried"}:
        return hold("not-registered")
    if raw["aligned"] is None:
        return hold("too-little-visible-surface")
    if raw["aligned"] <= CLEAR:
        if not parent["pass_edges"]:
            return hold("buried-elsewhere")
        return hold("no-continuation", "keep")
    if raw["aligned"] < ALERT:
        return hold("ambiguous-reflection")
    if not budget:
        return hold("no-budget")
    a = rgb(image)
    for width in [11, 15][:budget]:
        candidate, mask = recover(a, drink, hidden, width)
        if np.any(mask & ~drink) or mask.mean() > 0.005:
            return hold("oversized-patch")
        if protect is not None and np.any((np.asarray(protect) > 0) & mask):
            return hold("protected")
        changed = np.any(rgb(candidate) != a, axis=2)
        if np.any(changed & ~mask):
            raise ValueError("Outside liquid or scope")
        result = signal(candidate, pts)
        after = optical(candidate, m)
        report["attempts"].append(
            dict(width=width, measure=result, failed=after["bad"])
        )
        if changed.any() and result["aligned"] <= CLEAR and after["pass_edges"]:
            report.update(
                decision="candidate",
                reason="suppressed-continuation",
                changed=int(changed.sum()),
                area=int(mask.sum()),
                final=result,
            )
            return candidate, mask_image(mask), report
    return hold("recheck-failed")


def export(folder, im, m, *, protect=None):
    folder.mkdir()
    edited, region, row = check(im, m, opaque=True, protect=protect)
    if row["decision"] == "candidate":
        follow, _, meta = check(edited, m, opaque=True, protect=protect)
        if meta["decision"] != "keep" or follow.tobytes() != edited.tobytes():
            raise ValueError("Correction repeated")
        row["stable"] = True
    im.save(folder / "before.png")
    edited.save(folder / "result.png")
    region.save(folder / "area.png")
    _, pts, _ = footprints(m)
    mask_image(pts).save(folder / "sample.png")
    heatmap(im, edited).save(folder / "difference.png")
    reversible(folder / "project.ora", im, region, edited)
    save(folder / "check.json", row)
    return row


def probe(m, im):
    drink, pts, hidden = footprints(m)
    table = []
    for typ in [
        "original",
        "submerged",
        "protected",
        "undeclared",
        "no-budget",
        "unregistered",
    ]:
        a = rgb(im).copy()
        if typ != "original":
            a[hidden] = [151, 159, 173]
        if typ == "unregistered":
            a[:] = 255
        base = Image.fromarray(a)
        out, mask, log = check(
            base,
            m,
            opaque=typ != "undeclared",
            protect=mask_image(pts) if typ == "protected" else None,
            budget=0 if typ == "no-budget" else 2,
        )
        expected = {
            "original": "keep",
            "submerged": "candidate",
            "undeclared": "skip",
        }.get(typ, "review")
        diff = np.any(rgb(out) != a, axis=2)
        ok = bool(
            log["decision"] == expected
            and not np.any(diff & ~drink)
            and not np.any(diff & (np.asarray(mask) == 0))
        )
        table.append(dict(case=typ, expected=expected, passed=ok, **log))
    return table


def gallery(out, rows):
    parts = [
        """<!doctype html><html lang="zh"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
    <title>被茶面遮住的勺子</title><style>body{font:16px/1.65 system-ui;background:#f7f4ec;color:#23353e;max-width:1150px;margin:35px auto;padding:0 14px}article{border-top:1px solid #cfc9bc;padding:12px 0 24px}h1,h2{font:normal 32px SimSun,serif}h2{font-size:23px}img{width:100%;display:block;aspect-ratio:1}a{color:#14675e}section{display:grid;grid-template-columns:1fr 1fr;gap:13px}section div{position:relative;overflow:hidden;aspect-ratio:3/1.4;background:#efeada;border-radius:5px}section img{position:absolute;width:208%;left:-54%;top:-124%}b{color:#93421e}table{width:100%;font-variant-numeric:tabular-nums;border-collapse:collapse;white-space:nowrap}td,th{text-align:left;border-bottom:1px solid #d3cfc4;padding:7px 10px}p{max-width:54em}.scroll{overflow:auto}small{color:#53616a}@media(max-width:700px){section{display:block}section div{margin-bottom:9px}}</style>
    <small>ATELIER　/　02E　　OCCLUSION</small><h1>被茶面遮住的勺子</h1>
    <p>这个镜头指定液体不透明。单独取茶面内部被遮挡的勺柄轮廓，寻找附近的图像边缘。高比例也可能来自倒影，不能据此判断真实茶水是否透明。这里的候选借用同杯另一侧的茶面纹理，保留原图供复核。</p><p>点击局部图可打开完整画幅。1729 的分区深度图参与了检查方法开发，其余图单列。此页不会改写原始评分。</p>"""
    ]
    for key, row in rows.items():
        if row["decision"] != "candidate":
            continue
        parts.append(
            f'<article><h2>{key}　·　局部调整候选</h2><section><a href="{key}/before.png">生成原图<div><img alt="原图杯口" src="{key}/before.png"></div></a><a href="{key}/result.png">茶面调整<div><img alt="调整后杯口" src="{key}/result.png"></div></a></section>'
        )
        parts.append(
            f'<p>邻近边缘比例从 <b>{row["initial"]["aligned"]:.1%}</b> 降至 <b>{row["final"]["aligned"]:.1%}</b>。修改 {row["changed"]:,} 像素，保护区变化 {row["outside"]} 像素。</p><a href="{key}/project.ora">分层文件</a>　<a href="{key}/area.png">允许修改区</a>　<a href="{key}/sample.png">检查点</a>　<a href="{key}/difference.png">差异</a>　<a href="{key}/check.json">记录</a></article>'
        )
    parts.append(
        '<h2>所有原图</h2><div class="scroll"><table><thead><tr><th>样本</th><th>原投影检查</th><th>茶面原值</th><th>结果值</th><th>处理</th><th>越界像素</th></tr></thead><tbody>'
    )
    for key, r in rows.items():
        action = {"keep": "保留", "review": "待审", "candidate": "另存候选"}[
            r["decision"]
        ]
        first = "通过" if r["parent_pass"] else "待查"
        parts.append(
            f'<tr><td><a href="{key}/before.png">{key}</a></td><td>{first}</td><td>{r["initial"]["aligned"]:.1%}</td><td>{r["final"]["aligned"]:.1%}</td><td>{action}</td><td>{r["outside"]}</td></tr>'
        )
    parts.append(
        '</tbody></table></div><p><a href="results.json">数据与故障测试</a>　同一张原图分两套方法检查，只计一次采样。</p></html>'
    )
    (out / "index.html").write_text("\n".join(parts), encoding="utf-8")


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--cup", required=True)
    parser.add_argument("--opaque", action="store_true", required=True)
    parser.add_argument("--native", action="store_true")
    parser.add_argument(
        "--krita", type=Path, default=Path("D:/Krita (x64)/bin/krita.exe")
    )
    args = parser.parse_args()
    from .c_report import data_source

    raw = data_source(args.cup, "cup")
    src = folder_for(args.cup, "02c-cup")
    guides = folder_for(raw["guide"], "02c-guides")
    out = new_run("02c-opaque")
    print("BEGIN", out.name, flush=True)
    shots = {}
    tests = {}
    for code in ("H", "L"):
        _, m, flat = target_data(guides, code)
        shots[code] = m
        tests[code] = probe(m, flat)
    if not all(r["passed"] for t in tests.values() for r in t):
        raise ValueError("Unexpected fault-test outcome")
    rows = {}
    for key, r in raw["rows"].items():
        if r["arm"] == "plate":
            continue
        pose = r["pose"]
        im = load_png(src / "cards" / key / "original.png", "RGB")
        item = export(out / key, im, shots[pose])
        if item["parent_pass"] != r["grade"]["before"]["pass_edges"]:
            raise ValueError("Initial grade changed")
        mirrored = optical(im, shots["H" if pose == "L" else "L"])
        rows[key] = dict(
            **item,
            opposite_view=mirrored,
            pose=pose,
            development=r["arm"] in ("mapH", "mapL") and r["seed"] == 1729,
        )
        print(
            key,
            item["decision"],
            item["initial"]["aligned"],
            item["final"]["aligned"],
            flush=True,
        )
    chosen = next((k for k in rows if rows[k]["decision"] == "candidate"), None)
    if args.native and chosen:
        native_stack(args.krita, out, f"{chosen}/project.ora", "surface")
    save(
        out / "results.json",
        dict(
            cup=src.name,
            native_example=chosen if args.native else None,
            study="Additional local measurement. No change to raw grades.",
            version=digest(__file__),
            clear=CLEAR,
            alert=ALERT,
            min_points=MIN_POINTS,
            injected=tests,
            rows=rows,
        ),
    )
    gallery(out, rows)
    seal(out)
    print("VERIFIED", out.name, verify(out), flush=True)


if __name__ == "__main__":
    main()
