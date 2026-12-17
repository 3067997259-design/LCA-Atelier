"""Local 02C workbench. It never imports a backend or starts generation."""

import json
from pathlib import Path
from PIL import Image
from .common import digest, new_run, read, save, seal, verify
from .demo import export_krita, layer_change_counts
from .canvas import read_ora, render


def native_stack(krita, folder, project, stem):
    stack = folder / project
    size, layers = read_ora(stack)
    kra = folder / (stem + ".kra")
    ora = folder / (stem + "-verify.ora")
    png = folder / (stem + "-verify.png")
    export_krita(krita, folder, stack, kra)
    export_krita(krita, folder, kra, ora)
    export_krita(krita, folder, kra, png)
    other, decoded = read_ora(ora)
    if other != size or len(layers) != len(decoded):
        raise ValueError("KRA size or layer count drift")
    changes = layer_change_counts(size, layers, decoded)
    if any(changes):
        raise ValueError("KRA channel drift")
    if [k.visible for k in layers] != [k.visible for k in decoded]:
        raise ValueError("KRA visibility drift")
    with Image.open(png) as image:
        if (
            image.size != size
            or image.convert("RGBA").tobytes() != render(size, layers).tobytes()
        ):
            raise ValueError("KRA visible merge drift")
    save(
        folder / (stem + "-native.json"),
        dict(
            source=digest(stack),
            krita=digest(krita),
            file=digest(kra),
            layers=len(layers),
            changed=changes,
            composite=0,
        ),
    )


def write_bench(folder):
    from .vessel import pair
    from .draw3 import COLORS
    from .tracer import NAMES

    html = Path(__file__).with_name("tabletop.html").read_text(encoding="utf8")
    for k, v in [
        ("SCENE", pair().json()),
        ("LABELS", NAMES),
        ("PALETTE", COLORS.tolist()),
    ]:
        html = html.replace("__" + k + "__", json.dumps(v, allow_nan=False))
    with (folder / "index.html").open("x", encoding="utf8") as f:
        f.write(html)


def bench():
    folder = new_run("02c-studio")
    write_bench(folder)
    seal(folder)
    print(folder.name, verify(folder))
    return folder


def open_scene(path):
    if path.stat().st_size > 65536:
        raise ValueError("Scene too large")
    return read(path)


def render_tea(args):
    from .vessel import pair, Table, audit3, propose3
    from .draw3 import export_scene

    scene = (
        Table.load(open_scene(args.scene))
        if args.scene
        else pair(-1 if args.mirror else 1)
    )
    folder = new_run("02c-tea")
    report = audit3(scene)
    save(folder / "params.json", scene.json())
    save(folder / "checks.json", report)
    if report["ok"]:
        export_scene(scene, folder, "tea")
        if args.native:
            native_stack(args.krita, folder, "tea.ora", "tea")
    else:
        proposed = propose3(scene)
        if proposed:
            save(folder / "suggestion.json", proposed.json())
    seal(folder)
    print(folder.name, verify(folder), "pass" if report["ok"] else "review")
    if not report["ok"]:
        raise SystemExit(2)


def load_png(path, mode):
    with Image.open(path) as im:
        if (
            im.size != (1024, 1024)
            or im.format != "PNG"
            or getattr(im, "n_frames", 1) != 1
        ):
            raise ValueError("Choose a single 1024 x 1024 PNG")
        if "transparency" in im.info or (
            "A" in im.getbands() and im.getchannel("A").getextrema() != (255, 255)
        ):
            raise ValueError("Transparent inputs require an explicit background")
        if mode == "L" and im.mode != "L":
            raise ValueError("Use a single-channel, 8-bit protection mask")
        if mode == "RGB" and im.mode not in ("RGB", "RGBA"):
            raise ValueError("Use a full colour input")
        return im.convert(mode)


def correct_sheet(args):
    from .paper_fix import export_repair
    from .experiments_c import paper_scene
    from .geometry import audit

    s = open_scene(args.scene) if args.scene else paper_scene(args.pose)
    if not audit(s)["ok"]:
        raise ValueError("Unsupported target")
    original = load_png(args.base, "RGB")
    guard = load_png(args.protect, "L") if args.protect else None
    out = new_run("02c-fix")
    save(out / "scene.json", s)
    if guard:
        guard.save(out / "protect.png")
    r = export_repair(out / "paper", original, s, guard)
    if args.native:
        native_stack(args.krita, out, "paper/project.ora", "paper")
    seal(out)
    print(out.name, verify(out), r["decision"], r["reason"])
    if r["decision"] == "review":
        raise SystemExit(2)


def options(commands):
    def native(p):
        p.add_argument("--native", action="store_true")
        p.add_argument(
            "--krita", type=Path, default=Path("D:/Krita (x64)/bin/krita.exe")
        )

    commands.add_parser("tea-studio").set_defaults(run=lambda _: bench())
    p = commands.add_parser("tea")
    g = p.add_mutually_exclusive_group()
    g.add_argument("--scene", type=Path)
    g.add_argument("--mirror", action="store_true")
    native(p)
    p.set_defaults(run=render_tea)
    p = commands.add_parser("fix-paper")
    p.add_argument("--base", type=Path, required=True)
    g = p.add_mutually_exclusive_group(required=True)
    g.add_argument("--pose", choices=list("UVPMER"))
    g.add_argument("--scene", type=Path)
    p.add_argument("--protect", type=Path)
    native(p)
    p.set_defaults(run=correct_sheet)

    def stress(_):
        from .c_stress import exercise

        exercise()

    commands.add_parser("check-scenes").set_defaults(run=stress)
