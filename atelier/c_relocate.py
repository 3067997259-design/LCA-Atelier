"""Controlled U <-> V editing on one photograph-like illustration.

Only an explicit relocation request can use this path. The automatic
paper repair keeps its independent displacement cap.
"""

import argparse
from time import perf_counter
from pathlib import Path

import cv2 as cv
import numpy as np
from PIL import Image

from .common import new_run, save, read, seal, verify, digest
from .c_measure import evidence
from .experiments_c import paper_scene, prompt, SEEDS
from .paper_fix import (
    paper_reference,
    compare_paper,
    polygon,
    dilate,
    propose,
    reconstruct_wood,
    blend,
)
from .sight import observe, rgb
from .teaware import reversible
from .canvas import heatmap
from .c_tools import load_png, native_stack


def bounds(points):
    q = np.asarray(points)
    return np.r_[q.min(axis=0), q.max(axis=0)]


def iou(a, b):
    def area(d):
        return np.prod(np.maximum(d[2:] - d[:2], 0))

    inter = area(np.r_[np.maximum(a[:2], b[:2]), np.minimum(a[2:], b[2:])])
    return round(float(inter / (area(a) + area(b) - inter)), 5)


def locate(base, pose):
    target = paper_reference(paper_scene(pose))
    measured = observe(base, target["side"])
    scores = compare_paper(measured, target)
    if "corners" in measured:
        # MOSS stores y,x in its user layout, relative to the canvas centre.
        y0, x0, y1, x1 = prompt(pose)["items"][1]["bbox"]
        box = np.array([x0, y0, x1, y1], dtype=float) + 512
        obs = bounds(measured["corners"])
        d = (obs[:2] + obs[2:] - box[:2] - box[2:]) * 0.5
        scores.update(
            iou=iou(obs, box),
            offset_px=round(float(np.linalg.norm(d)), 3),
            center=measured["center"],
        )
    return target, measured, scores


def relocate(base, source_pose, protect=None):
    """Only two approved stations on the right of the book, in a known empty lane."""
    if source_pose not in ("U", "V"):
        raise ValueError("Choose a U or V starting station")
    dest = "V" if source_pose == "U" else "U"
    old, before, score = locate(base, source_pose)
    new = paper_reference(paper_scene(dest))
    original = rgb(base)
    log = dict(
        source=source_pose,
        target=dest,
        before=score,
        attempts=[],
        changed=0,
        outside=0,
        decision="review",
    )

    def hold(why):
        log["reason"] = why
        return base.copy(), Image.new("L", base.size), log

    if not score["pass"] or before.get("quality", 0) < 0.79:
        return hold("start-needs-registration")
    if old["book"] != new["book"] or old["side"] != new["side"]:
        return hold("different-scene")
    old_area = dilate(polygon(before["corners"]), 15)
    destination = polygon(new["corners"])
    mask = dilate(old_area, 4) | dilate(destination, 11)
    yy, xx = np.where(mask)
    if (
        xx.min() < 676
        or xx.max() >= 1011
        or yy.min() < 12
        or yy.max() > 1011
        or len(xx) > 0.095 * original.shape[0] * original.shape[1]
    ):
        return hold("unsafe-scope")
    if np.any(mask & dilate(polygon(new["book"]), 9)):
        return hold("near-book")
    if protect is not None:
        if protect.mode != "L" or protect.size != base.size:
            raise ValueError(
                "A single 1024 x 1024 greyscale protection mask is required"
            )
        if np.any((mask > 0) & (np.asarray(protect) > 0)):
            return hold("protected")
    # Relocation uncovers a wider area than a subpixel registration. Include the
    # former contact shadow, but keep the new bookmark and shadow fully visible.
    under = reconstruct_wood(original, old_area)
    exposed = cv.GaussianBlur(old_area, (9, 9), 1.25)
    exposed[dilate(destination, 8) > 0] = 0
    for n in range(2):
        projected = propose(original, before, new, mask, n == 1)
        output = Image.fromarray(blend(rgb(projected), under, exposed))
        _, observed, after = locate(output, dest)
        log["attempts"].append(after)
        difference = np.any(rgb(output) != original, axis=2)
        if difference[mask == 0].any():
            raise ValueError("Drift beyond authorized area")
        if after["pass"] and difference.any() and observed["quality"] >= 0.79:
            log.update(
                decision="moved",
                reason="verified",
                after=after,
                area=int((mask > 0).sum()),
                changed=int(difference.sum()),
                outside=int(difference[mask == 0].sum()),
                displacement=round(observed["center"][1] - before["center"][1], 3),
                inference="Background under the old bookmark is estimated. The rest of the scene is copied unchanged.",
            )
            return output, Image.fromarray(mask), log
    return hold("postcheck-failed")


def write_one(p, base, pose, protect=None):
    p.mkdir()
    output, mask, log = relocate(base, pose, protect)
    base.save(p / "source.png")
    mask.save(p / "area.png")
    output.save(p / "result.png")
    if protect is not None:
        protect.save(p / "protect.png")
    heatmap(base, output).save(p / "difference.png")
    reversible(p / "project.ora", base, mask, output)
    log.update(source_sha=digest(p / "source.png"), output_sha=digest(p / "result.png"))
    return log


def pair_data(folder, home, start, end, pose):
    root = folder / "cards"
    a, b = root / start, root / end
    src = load_png(a / "result.png", "RGB")
    log = write_one(home / start, src, pose)
    raw = load_png(a / "original.png", "RGB")
    other = load_png(b / "original.png", "RGB")
    _, _, orig = locate(raw, pose)
    _, _, second = locate(other, log["target"])
    log.update(raw_from=orig, raw_to=second, other=end)
    if log["decision"] == "moved":
        # Account for the initial registration pass too, against the original raw image.
        area = np.asarray(load_png(home / start / "area.png", "L")) > 0
        full = area | (np.asarray(load_png(a / "area.png", "L")) > 0)
        old = rgb(raw).astype(np.int16)
        regenerated = np.abs(rgb(other) - old).max(axis=2)
        fixed = np.abs(rgb(load_png(home / start / "result.png", "RGB")) - old).max(
            axis=2
        )
        if fixed[~full].any():
            raise ValueError("Combined registration drift")
        log["comparison"] = dict(
            protected=int((~full).sum()),
            unchanged_local=int((fixed[~full] == 0).sum()),
            changed_redraw=int((regenerated[~full] > 0).sum()),
            changed_over16_redraw=int((regenerated[~full] > 16).sum()),
            local_changed=int((fixed > 0).sum()),
            local_outside=int((fixed[~full] > 0).sum()),
        )
        Image.fromarray(np.uint8(full) * 255).save(home / start / "union.png")
        raw.save(home / start / "first.png")
        other.save(home / start / "independent.png")
        reversible(
            home / start / "combined.ora",
            raw,
            Image.fromarray(np.uint8(full) * 255),
            load_png(home / start / "result.png", "RGB"),
        )
    return log


def gallery(out, records):
    html = [
        """<!doctype html><html lang="zh"><meta charset="utf-8">
    <meta name="viewport" content="width=device-width,initial-scale=1">
    <title>一张桌面上的两次落笔</title>
    <style>body{background:#f6f3ec;margin:30px auto;max-width:1330px;padding:0 18px;color:#253743;font:16px/1.7 system-ui}h1,h2{font-family:SimSun,serif;font-weight:500}h2{margin:9px 0}a{color:#096963}b{color:#9e5225}article{padding:10px 0 25px;border-top:1px solid #cbc7bc}section{display:grid;grid-template-columns:repeat(3,1fr);gap:10px}img{display:block;width:100%;margin-top:6px;border-radius:5px}small{color:#536268} @media(max-width:700px){section{grid-template-columns:1fr}}</style>
    <small>ATELIER　/　02A　×　02E</small><h1>同一张桌面，只移动书签</h1>
    <p>左图和中图是同种子、不同位置框的两次生成。右图用左图为底，先校正纸签，再重投影到目标位置。木纹被遮挡的地方是估计值。点击查看原图。</p>"""
    ]
    for key, r in records.items():
        label = "向下" if key.startswith("up") else "向上"
        html.append(f"<article><h2>{label}移 279 像素　·　{key.split('_')[1]}</h2>")
        if r["decision"] != "moved":
            html.append("<p>保留原图待审</p></article>")
            continue
        c = r["comparison"]
        pct = c["changed_over16_redraw"] / c["protected"]
        html.append(
            f'<section><a href="{key}/first.png">起始首图<img alt="起始首图" src="{key}/first.png"></a><a href="{key}/independent.png">重新生成<img alt="整图重画" src="{key}/independent.png"></a><a href="{key}/result.png">局部移动<img alt="局部移动" src="{key}/result.png"></a></section>'
        )
        html.append(
            f"<p>局部实测位移 {r['displacement']:+.2f} px。合并校准和移动后，保护区 {c['protected']:,} 像素，<b>改变 {c['local_outside']} 像素</b>。重新生成时，保护区内有 {pct:.1%} 的像素至少一个色道变化超过 16 级。</p>"
        )
        html.append(
            f'<a href="{key}/combined.ora">原图和修改层</a>　<a href="{key}/union.png">合并允许区</a>　<a href="{key}/source.png">校准后的起点</a>　<a href="{key}/difference.png">移动差异</a></article>'
        )
    html.append(
        '<a href="results.json">完整记录</a>　仅供审阅。上下两个方向共用同一对首图。</html>'
    )
    (out / "index.html").write_text("\n".join(html), encoding="utf-8")


def main():
    parser = argparse.ArgumentParser()
    p = parser.add_mutually_exclusive_group(required=True)
    p.add_argument("--paper")
    p.add_argument("--base", type=Path)
    parser.add_argument("--from-pose", choices=["U", "V"])
    parser.add_argument("--protect", type=Path)
    parser.add_argument("--native", action="store_true")
    parser.add_argument(
        "--krita", type=Path, default=Path("D:/Krita (x64)/bin/krita.exe")
    )
    args = parser.parse_args()
    start = perf_counter()
    if args.paper:
        if args.from_pose or args.protect:
            parser.error("Use --base for a custom source or mask")
        src = evidence(args.paper, "02c-paper")
        jobs = read(src / "results.json")["rows"]
        records = {}
        out = new_run("02c-placement")
        for pose, u, v in [("U", "up", "down"), ("V", "down", "up")]:
            for sd in SEEDS:
                key = u + "_" + str(sd)
                dest = v + "_" + str(sd)
                if key not in jobs or dest not in jobs:
                    continue
                if any(
                    jobs[k]["grade"]["result_hash"]
                    != digest(src / "cards" / k / "result.png")
                    for k in [key, dest]
                ):
                    raise ValueError("Source hash mismatch")
                records[key] = pair_data(src, out, key, dest, pose)
        if not records:
            raise ValueError("No paired samples")
        gallery(out, records)
        if args.native and (out / "up_1729" / "combined.ora").is_file():
            native_stack(args.krita, out, "up_1729/combined.ora", "placement")
    else:
        if not args.from_pose:
            parser.error("Choose --from-pose U or V")
        base = load_png(args.base, "RGB")
        protect = load_png(args.protect, "L") if args.protect else None
        out = new_run("02c-placement")
        records = {"edit": write_one(out / "edit", base, args.from_pose, protect)}
        if args.native:
            native_stack(args.krita, out, "edit/project.ora", "placement")
    save(
        out / "results.json",
        dict(
            paper=args.paper,
            records=records,
            seconds=round(perf_counter() - start, 3),
            source=digest(__file__),
        ),
    )
    seal(out)
    print(
        "VERIFIED",
        out.name,
        verify(out),
        [(k, r["decision"]) for k, r in records.items()],
    )
    if any(r["decision"] == "review" for r in records.values()):
        raise SystemExit(2)


if __name__ == "__main__":
    main()
