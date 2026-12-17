"""Reconcile the two unfinished 02C controls. This command never submits a job."""

import argparse
import csv

from .common import RUNS, read, new_run, save, verify, seal, digest
from .c_measure import collection, evidence, picture, need
from .c_opaque import export
from .c_tools import load_png
from .c_verify import replay
from .teaware import target_data, export_cup, optical


BASE = "20261214T131922Z-02c-cup-08fb9e10c4"
PAIRS = (("zH_1729", "zL_1729"), ("mapH_2718", "mapL_2718"))


def trace(folder):
    with (folder / "samples.csv").open(encoding="utf8") as f:
        lines = list(csv.DictReader(f))
    spare = [float(x["commit_free_mib"]) for x in lines]
    start = read(folder / "summary.json")["pre"]["commit_free_min_mib"]
    return dict(
        initial=start,
        minimum=min(spare),
        drop=round(start - min(spare), 1),
        remaining=spare[-1],
        under_650=sum(x < 650 for x in spare),
        samples=len(lines),
        disk=read(folder / "summary.json").get("min_system_free_mib"),
    )


def reconcile(baseline, results, workers):
    expected = {y for _, y in PAIRS}
    need(set(results) - set(baseline) == expected, "Both missing views are required")
    need(set(baseline) <= set(results), "Lost an original")
    for key, prior in baseline.items():
        need(results[key]["receipt"] == prior["receipt"], "Archive substitution")
    for key in expected:
        single = results[key]["run"]
        item = next(w for w in workers if w["run"] == single)
        need(item["n"] == 1 and not item["partial"], "New views must be isolated")
    for h, left in PAIRS:
        a, b = results[h], results[left]
        need(a["pose"] == "H" and b["pose"] == "L", "Mirrored cameras required")
        for field in ("seed", "condition", "mode", "denoise", "end"):
            need(a[field] == b[field], "Incomparable controls")


def inspect(name, raw, folder, guides):
    with_image = load_png(picture(raw), "RGB")
    pose = raw["pose"]
    _, m, _ = target_data(guides, pose)
    _, other, _ = target_data(guides, "H" if pose == "L" else "L")
    item = folder / name
    item.mkdir()
    a = export_cup(item / "global", with_image, guides, pose)
    b = export(item / "opaque", with_image, m)
    checks = {}
    for s, no_edit in (
        ("global", a["decision"] != "corrected"),
        ("opaque", b["decision"] != "candidate"),
    ):
        checks[s] = replay(
            item / s, picture(raw), "result.png", "area.png", "project.ora", no_edit
        )
    need(digest(picture(raw)) == raw["receipt"]["sha256"], "Output substitution")
    return dict(
        run=raw["run"],
        elapsed=raw["receipt"]["elapsed_s"],
        edges=a["before"]["pass_edges"],
        mirror=optical(with_image, other)["pass_edges"],
        opaque=b,
        checks=checks,
    )


def build(paints):
    base = read(evidence(BASE, "02c-cup") / "results.json")
    old = [w["run"] for w in base["workers"]]
    rows, workers, cache, guide = collection(old + paints, "cup")
    reconcile(base["rows"], rows, workers)
    sources = {}
    for name in old + paints:
        r = RUNS / name
        meta = read(r / "summary.json")
        sources[name] = dict(status=meta["status"], trace=trace(r), jobs=meta["jobs"])
    folder = new_run("02c-supplement")
    sources_dir = evidence(guide, "02c-guides")
    audit = {}
    parts = [
        """<!doctype html><html lang="zh"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>杯勺对照补遗</title><style>body{max-width:1100px;margin:32px auto;background:#f7f4ec;color:#1e373b;font:15px/1.65 system-ui;padding:0 2%}a{color:#006455}h1,h2{font-family:SimSun,serif;font-weight:500}article{display:grid;grid-template-columns:1fr 1fr;gap:16px;margin-bottom:30px}section{background:#fffdf8;border:1px solid #ded8ce;border-radius:10px;padding:12px}img{width:100%}small{color:#496760}@media(max-width:640px){article{display:block}section{margin:8px 0}}</style>
<h1>杯柄和银勺 · 两组镜像实验</h1><p>每组使用相同文字和种子。右柄沿用首轮，左柄在独立进程补齐。点击原图查看完整像素。液面检查只适用于明确要求不透明的镜头。</p><a href="results.json">运行与审查记录</a>"""
    ]
    for h, left in PAIRS:
        parts.append(
            "<h2>"
            + ("仅深度 · 1729" if h.startswith("z") else "分区与深度 · 2718")
            + "</h2><article>"
        )
        for key in (h, left):
            s = inspect(key, rows[key], folder, sources_dir)
            audit[key] = s
            t = s["opaque"]
            action = {
                "review": "保留待审",
                "candidate": "另存候选",
                "keep": "保留原图",
            }[t["decision"]]
            status = "满足" if s["edges"] else "待核对"
            parts.append(
                f'<section><a href="{key}/global/original.png"><img alt="{key}" src="{key}/global/original.png"></a><br>{key}　·　{round(s["elapsed"])} 秒<br>整体轮廓{status}。内部隐藏轮廓匹配 {100 * t["initial"]["aligned"]:.1f}%，{action}。<br><a href="{key}/opaque/result.png">复核结果</a>　<a href="{key}/global/check.json">轮廓证据</a>　<a href="{key}/opaque/project.ora">分层稿</a></section>'
            )
        parts.append("</article>")
    (folder / "index.html").write_text("".join(parts) + "</html>", encoding="utf8")
    save(
        folder / "results.json",
        dict(
            base=BASE,
            rows=audit,
            cache=cache,
            guide=guide,
            sources=sources,
            new_runs=paints,
            workers=workers,
            source=digest(__file__),
        ),
    )
    seal(folder)
    print("VERIFIED", folder.name, verify(folder))
    return folder


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("--paint", nargs="+", required=True)
    build(p.parse_args().paint)
