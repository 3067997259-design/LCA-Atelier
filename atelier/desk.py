"""Deterministic 2D construction passes. No model, network or external artwork."""

import math
import json
from pathlib import Path

from PIL import Image, ImageDraw, ImageChops
from .canvas import Layer, read_ora, render, write_ora
from .common import new_run, save, seal, verify
from .geometry import audit, projected, check_fixtures, propose_move, LIMITS
from .prompting import expected_layout, layout_nodes, NEGATIVE
from .stage import local_xy, project, project_many, sample
from .recipes import compile_profile
from .demo import export_krita, native, layer_change_counts


def load_scene(path):
    if path.stat().st_size > 32768:
        raise ValueError("Scene file too large")

    def unique(pairs):
        if len(dict(pairs)) != len(pairs):
            raise ValueError("Duplicate scene key")
        return dict(pairs)

    return json.loads(path.read_text(encoding="utf-8-sig"), object_pairs_hook=unique)


def layout_workflow(scene, seed=1729):
    """Emit a portable *data only* Comfy API graph. Running it is never a side effect."""
    if not audit(scene)["ok"]:
        raise ValueError("Fix the drawing before exporting a workflow")
    graph, _ = compile_profile("moss", seed)
    graph["2"]["inputs"]["device"] = "cpu"
    graph["4"]["inputs"].update(width=scene["canvas"][0], height=scene["canvas"][1])
    graph["6"]["inputs"]["text"] = ["11", 0]
    graph["7"]["inputs"]["text"] = NEGATIVE
    graph["9"]["class_type"] = "VAEDecodeTiled"
    graph["9"]["inputs"].update(
        tile_size=384, overlap=64, temporal_size=64, temporal_overlap=8
    )
    graph["5"]["inputs"]["filename_prefix"] = "atelier_desk"
    graph.update(layout_nodes(scene))
    return graph


def pixels(points):
    return [(round(x), round(y)) for x, y in points]


def solid_mask(size, poly):
    im = Image.new("L", size)
    ImageDraw.Draw(im).polygon(pixels(poly), fill=255)
    return im


def mattes(s):
    p = projected(s)
    masks = {k: solid_mask(tuple(s["canvas"]), corners) for k, corners in p.items()}
    masks["bookmark"] = ImageChops.subtract(masks["bookmark"], masks["hole"])
    masks["desk_visible"] = ImageChops.subtract(
        masks["desk"], ImageChops.lighter(masks["book"], masks["bookmark"])
    )
    return masks


def wireframe(s, ink="#38454d", guides=False):
    size = tuple(s["canvas"])
    p = projected(s)
    result = Image.new("RGBA", size)
    d = ImageDraw.Draw(result)
    if guides:
        w, h = s["desk"]["w"], s["desk"]["h"]
        for n in range(1, 12):
            d.line(
                pixels(project_many(s, [(n * w / 12, 0), (n * w / 12, h)])),
                fill="#92b9b3",
                width=1,
            )
        for n in range(1, 10):
            d.line(
                pixels(project_many(s, [(0, n * h / 10), (w, n * h / 10)])),
                fill="#92b9b3",
                width=1,
            )
        for name, bb in audit(s)["canvas_boxes"].items():
            d.rectangle(
                bb, outline="#c74d28" if name == "bookmark" else "#116c72", width=2
            )
        return result
    for k in ("desk", "book", "bookmark", "hole"):
        poly = pixels(p[k])
        d.line(poly + [poly[0]], fill=ink, width=2, joint="curve")
    book = s["book"]

    def on_book(u, v):
        return project(s, *local_xy(book, u * book["w"], v * book["h"]))

    d.line(pixels([on_book(0.5, 0.02), on_book(0.5, 0.97)]), fill=ink, width=2)
    for a, b in ((0.016, 0.50), (0.50, 0.984)):
        page = corners_for_page(on_book, a, b)
        d.line(pixels(page + [page[0]]), fill=ink, width=1)
    return result


def corners_for_page(point, u0, u1):
    # A small bow denotes the fore edge of the leaf. The rectangular cover sets the footprint.
    us = [i / 32 for i in range(33)]
    return [
        point(u0 + (u1 - u0) * u, 0.036 - 0.021 * math.sin(u * math.pi)) for u in us
    ] + [
        point(u0 + (u1 - u0) * u, 0.964 - 0.024 * math.sin(u * math.pi))
        for u in reversed(us)
    ]


def layers(s):
    w, h = size = tuple(s["canvas"])
    book = s["book"]
    p = projected(s)

    def on_book(u, v):
        return project(s, *local_xy(book, u * book["w"], v * book["h"]))

    def uv(a, b):
        return project(s, a * s["desk"]["w"], b * s["desk"]["h"])

    backdrop = Image.new("RGBA", size, "#e8e9e0")
    d = ImageDraw.Draw(backdrop)
    top = p["desk"][0][1]
    d.rectangle([0, 0, w, max(0, round(top))], fill="#dce8e8")
    for i in (0.06, 0.61, 0.91):
        d.rectangle(
            [round(i * w), 0, round(i * w + 18), max(0, round(top))], fill="#fff9e9"
        )
        d.line(
            [(round(i * w + 18), 0), (round(i * w + 18), round(top))],
            fill="#a1b7b9",
            width=2,
        )
    d.rectangle([0, round(top - 22), w, round(top)], fill="#fbf5e7")
    d.line([(0, round(top - 22)), (w, round(top - 22))], fill="#bcc8c4", width=2)
    desk = Image.new("RGBA", size)
    d = ImageDraw.Draw(desk)
    d.polygon(pixels(p["desk"]), fill="#ebcda6", outline="#986b51", width=2)
    for i in range(1, 8):
        d.line(pixels([uv(0, i / 8), uv(1, i / 8)]), fill="#d9b38d", width=1)
    for f in (0.05, 0.65):
        d.polygon(
            pixels(
                [
                    uv(f, 0),
                    uv(f + 0.19, 0),
                    uv(f + 0.08, 0.46),
                    uv(max(0, f - 0.07), 0.46),
                ]
            ),
            fill="#f4dcba",
        )
    cover = Image.new("RGBA", size)
    d = ImageDraw.Draw(cover)
    d.polygon(pixels(p["book"]), fill="#a96753", outline="#784936", width=2)
    d.polygon(
        pixels(
            [
                on_book(0.009, 0.026),
                on_book(0.991, 0.026),
                on_book(0.991, 0.984),
                on_book(0.009, 0.984),
            ]
        ),
        fill="#e6ceaf",
    )
    for y in (0.971, 0.977):
        d.line(pixels([on_book(0.01, y), on_book(0.99, y)]), fill="#ac9478", width=1)
    pages = []
    for i, (u0, u1, color) in enumerate(
        [(0.016, 0.50, "#fff9e8"), (0.50, 0.984, "#fffdf3")]
    ):
        page = Image.new("RGBA", size)
        d = ImageDraw.Draw(page)
        d.polygon(
            pixels(corners_for_page(on_book, u0, u1)),
            fill=color,
            outline="#a58e73",
            width=1,
        )
        for j, start in enumerate([0.482, 0.491, 0.497]):
            u = start if i == 0 else 1 - start
            d.line(
                pixels([on_book(u, 0.04), on_book(u, 0.96)]),
                fill=("#f3ead8", "#e7d8bf", "#c4ad8f")[j],
                width=(4, 3, 2)[j],
            )
        pages.append(page)
    mark = Image.new("RGBA", size)
    d = ImageDraw.Draw(mark)
    d.polygon(pixels(p["bookmark"]), fill="#e4e3df", outline="#706c69", width=2)
    # The perimeter is on the paper side, then the whole aperture is cut out.
    d = ImageDraw.Draw(mark)
    d.line(pixels(p["hole"] + [p["hole"][0]]), fill="#837566", width=4)
    d.polygon(pixels(p["hole"]), fill=(0, 0, 0, 0))
    return [
        Layer("08 · 构图框与透视格", wireframe(s, guides=True), visible=False),
        Layer("07 · 结构线", wireframe(s), visible=False),
        Layer("06 · 纸书签与圆孔", mark),
        Layer("05 · 右页", pages[1]),
        Layer("04 · 左页", pages[0]),
        Layer("03 · 书封与书口", cover),
        Layer("02 · 木桌", desk),
        Layer("01 · 窗与环境", backdrop),
    ]


def export_project(s, folder, krita=None):
    report = audit(s)
    save(folder / "scene.json", s)
    save(folder / "audit.json", report)
    if not report["ok"]:
        proposal = propose_move(s)
        if proposal:
            save(folder / "suggestion.json", proposal)
        return report
    pts = projected(s)
    save(folder / "corners.json", {k: pts[k] for k in ("book", "bookmark")})
    save(folder / "geometry.json", dict(units="screen px", polygons=pts, limits=LIMITS))
    save(folder / "layout.json", expected_layout(s))
    save(folder / "workflow.api.json", layout_workflow(s))
    passes = mattes(s)
    regions = Image.new("RGB", tuple(s["canvas"]), "#26344c")
    for k, mask in passes.items():
        mask.save(folder / f"mask-{k}.png")
    for k, color in [("desk", "#f0ae61"), ("book", "#007b74"), ("bookmark", "#c34070")]:
        regions.paste(color, mask=passes[k])
    regions.save(folder / "regions.png")
    stack = layers(s)
    size = tuple(s["canvas"])
    merged = write_ora(folder / "project.ora", size, stack)
    merged.save(folder / "flat.png")
    scaffold = merged.copy()
    scaffold.alpha_composite(stack[0].image)
    scaffold.save(folder / "overlay.png")
    line = Image.new("RGBA", size, "white")
    line.alpha_composite(stack[1].image)
    line.convert("RGB").save(folder / "contour.png")
    sz, restored = read_ora(folder / "project.ora")
    if (
        sz != size
        or len(restored) != len(stack)
        or render(sz, restored).tobytes() != merged.tobytes()
    ):
        raise ValueError("OpenRaster changed the drawing")
    if krita:
        native(krita, folder)
        export_krita(krita, folder, folder / "project.ora", folder / "desk.kra")
        export_krita(krita, folder, folder / "desk.kra", folder / "kra-check.png")
        with Image.open(folder / "kra-check.png") as image:
            if (
                image.size != size
                or image.convert("RGBA").tobytes() != merged.tobytes()
            ):
                raise ValueError("Native KRA changed composite")
        export_krita(krita, folder, folder / "desk.kra", folder / "kra-check.ora")
        recovered_size, recovered = read_ora(folder / "kra-check.ora")
        if recovered_size != size:
            raise ValueError("Native KRA changed the canvas")
        changes = layer_change_counts(size, stack, recovered)
        save(
            folder / "kra-layers.json",
            dict(
                layer_names=[layer.name for layer in recovered],
                hidden=[layer.name for layer in recovered if not layer.visible],
                changed_pixels=changes,
                composite_changed_pixels=0,
            ),
        )
        if any(changes):
            raise ValueError("KRA changed a layer")
    return report


def draft(args):
    source = load_scene(args.scene) if args.scene else sample(args.side)
    audit(source)
    folder = new_run("02-desk")
    print(folder, flush=True)
    report = export_project(source, folder, args.krita if args.native else None)
    if report["ok"]:
        from .desk_ui import make_editor

        from .writer import create, default_brief

        create(folder, source, default_brief())
        make_editor(folder, source)
        checks = check_fixtures()
        save(folder / "checks.json", checks)
        if checks["total"] != checks["correct"]:
            raise ValueError("Control failure")
    seal(folder)
    verify(folder)
    if not report["ok"]:
        raise SystemExit("Drawing blocked: " + ", ".join(report["violations"]))
    print("READY", folder / "index.html")


def check_desk(args):
    scene = load_scene(args.scene)
    observations = load_scene(args.corners) if args.corners else None
    if args.corners is not None and observations is None:
        raise ValueError("Null is not a set of corners")
    report = audit(scene, observations)
    if args.suggest and not report["ok"] and observations is None:
        report["proposed_scene"] = propose_move(scene)
    print(json.dumps(report, ensure_ascii=False, allow_nan=False, indent=2))
    if not report["ok"]:
        raise SystemExit(2)


def options(commands):
    inspect = commands.add_parser("check-desk")
    inspect.add_argument("--scene", type=Path, required=True)
    inspect.add_argument("--corners", type=Path)
    inspect.add_argument("--suggest", action="store_true")
    inspect.set_defaults(run=check_desk)
    parser = commands.add_parser("desk")
    group = parser.add_mutually_exclusive_group()
    group.add_argument("--scene", type=Path)
    group.add_argument("--side", choices=("left", "right"), default="right")
    parser.add_argument("--native", action="store_true")
    parser.add_argument(
        "--krita", type=Path, default=Path("D:/Krita (x64)/bin/krita.exe")
    )
    parser.set_defaults(run=draft)
