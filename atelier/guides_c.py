"""Guide creation is independent of the text encoder and sampler."""

from PIL import Image
from .common import ROOT, new_run, digest, save, seal, verify
from .canvas import render, write_ora, read_ora
from .desk import mattes, layers, wireframe
from .geometry import audit, projected
from .experiments_c import paper_scene, register, prompt


def write_paper(folder, code):
    s = paper_scene(code)
    masks = mattes(s)
    regions = Image.new("RGB", (1024, 1024), "#213551")
    for name, col in [
        ("desk", "#d89749"),
        ("book", "#247763"),
        ("bookmark", "#af336f"),
    ]:
        regions.paste(col, mask=masks[name])
    regions.save(folder / (code + "_regions.png"))
    layerset = layers(s)
    size = tuple(s["canvas"])
    ora = folder / (code + ".ora")
    flat = write_ora(ora, size, layerset)
    loaded, stack = read_ora(ora)
    if loaded != size or render(loaded, stack).tobytes() != flat.tobytes():
        raise ValueError("Invalid guide layers")
    flat.convert("RGB").save(folder / (code + "_flat.png"))
    drawing = Image.new("RGBA", size, "white")
    drawing.alpha_composite(wireframe(s))
    drawing.convert("RGB").save(folder / (code + "_line.png"))
    for k in ("book", "bookmark", "hole"):
        masks[k].save(folder / f"{code}_{k}.png")
    save(
        folder / f"{code}.json",
        dict(scene=s, audit=audit(s), projected=projected(s), layout=prompt(code)),
    )


def create_guides(mode):
    if mode not in ("paper", "vessel", "both"):
        raise ValueError("Choose paper, vessel or both")
    folder = new_run("02c-guides")
    paths = ["guides_c.py", "experiments_c.py"]
    if mode in ("paper", "both"):
        paths += ["desk.py", "geometry.py", "stage.py"]
        for code in "UVPMER":
            write_paper(folder, code)
        if prompt("P") != prompt("M"):
            raise ValueError("Unexpected treatment")
        for kind in ("flat", "regions", "line"):
            if digest(folder / f"P_{kind}.png") == digest(folder / f"M_{kind}.png"):
                raise ValueError("No change in guide")
    if mode in ("vessel", "both"):
        from .draw3 import export_pair

        paths += ["draw3.py", "vessel.py", "tracer.py"]
        export_pair(folder)
    save(
        folder / "study.json",
        dict(
            group=mode,
            plan=register(),
            sources={p: digest(ROOT / "atelier" / p) for p in paths},
        ),
    )
    seal(folder)
    print(folder.name, verify(folder))
    return folder


def options(commands):
    p = commands.add_parser("guides")
    p.add_argument("--group", choices=["paper", "vessel", "both"], default="both")
    p.set_defaults(run=lambda a: create_guides(a.group))
