"""Frozen local 02C study. Never load an executable graph from a user or output file."""

from copy import deepcopy
import json

from .common import read, ROOT
from .prompting import expected_layout, layout_nodes, text_graph, image_graph
from .stage import sample
from .geometry import audit
from .recipes import SEEDS

CODES = ("U", "V", "T", "J", "W")
GUIDES = ("U", "V", "P", "M", "H", "L", "E", "R")
CUP = (
    "A quiet sunny afternoon. Refined Japanese picture book illustration with pale colored pencil "
    "outlines, warm watercolour washes, soft contact shadows. A single smooth ivory porcelain mug "
    "on a maple desk beside a window, one curved loop handle, a thin teal stripe around the rim. "
    "Inside the mug is amber tea and a single slender silver teaspoon. Its bowl is hidden underneath "
    "the tea. Only the upper length of the spoon handle emerges above the tea and leans over the far rim. "
    "An elevated three quarter view. Entire mug and spoon in frame. No saucer, no lettering or people."
)
BED = (
    "Pastel illustration of a completely empty, uninterrupted light honey maple tabletop, facing a "
    "bright window, pale golden afternoon light, subtle fine grain and colored pencil texture. "
    "Slightly oblique high angle, soft diffuse sunlight and a distant window at the very top. No objects or people."
)
OVERHEAD = (
    "A quiet afternoon next to a window, directly overhead view of a light maple desktop, delicate "
    "colored pencil illustration, warm pastel sunlight. Both objects are entirely in frame and rest "
    "flat on wood, separated by a gap. No people or lettering."
)
PAPER = (
    "One plain narrow rectangular pale grey paper bookmark, shorter than the book. "
    "One small round hole cut through the paper near the top reveals the wood underneath."
)


def paper_scene(code):
    if code not in ("U", "V", "P", "M", "E", "R"):
        raise ValueError("Not a paper draft")
    s = sample("left" if code == "R" else "right")
    if code not in ("E", "R"):
        s["camera"].update(tilt=0, focal_px=1650, shift_y=12)
        item = s["bookmark"]
        if code in ("U", "V"):
            item["cy"] = 119 if code == "U" else 271
        else:
            item["angle"] = 10 if code == "P" else -10
            item["hole"].update(x=10 if code == "P" else 34, r=4 if code == "P" else 7)
    if not audit(s)["ok"]:
        raise ValueError(f"Invalid reference pose {code} {audit(s)['checks']}")
    return s


def prompt(code):
    if code in ("W", "J"):
        return BED if code == "W" else CUP
    scene = paper_scene("P" if code == "T" else code)
    p = expected_layout(scene)
    if code not in ("E", "R"):
        p["summary"]["caption"] = OVERHEAD
        p["items"][1]["caption"] = PAPER
    return p


def encode_graph(code):
    if code not in CODES:
        raise ValueError("Unknown condition")
    graph = text_graph("E")
    del graph["10"], graph["11"], graph["12"]
    if code in ("J", "W"):
        graph["6"]["inputs"]["text"] = prompt(code)
    else:
        g = layout_nodes(paper_scene("P" if code == "T" else code))
        g["10"]["inputs"]["editor_state"]["__value__"][1]["metadata"]["desc"] = PAPER
        g["11"]["inputs"]["prompt"] = OVERHEAD
        graph.update(g)
    graph["13"]["inputs"]["filename_prefix"] = "cond_" + code
    return graph


def check_caption(code, outputs):
    if code in ("U", "V", "T") and json.loads(outputs["12"]["text"][0]) != prompt(code):
        raise ValueError("Unexpected native input")


def register():
    if prompt("P") != prompt("M"):
        raise ValueError("Invalid paired control")
    return dict(
        schema="atelier.c/1",
        prompts={k: prompt(k) for k in CODES},
        seeds=list(SEEDS),
        protocols=["docs/02c-protocol.md"],
        scenes={k: paper_scene(k) for k in "UVPMER"},
        negative="same as 02A",
        variants=list(RECIPE),
    )


# Guide, positive embedding, mode, denoise, control_end.
RECIPE = {
    "up": ("U", "U", "txt", 1, 0),
    "down": ("V", "V", "txt", 1, 0),
    "shared": ("P", "T", "txt", 1, 0),
    "regionP": ("P", "T", "region", 1, 0.6),
    "regionM": ("M", "T", "region", 1, 0.6),
    "flatP": ("P", "T", "flat", 0.45, 0),
    "flatM": ("M", "T", "flat", 0.45, 0),
    "lineP": ("P", "T", "line", 0.45, 0),
    "lineM": ("M", "T", "line", 0.45, 0),
    "lightP": ("P", "T", "flat", 0.25, 0),
    "lightM": ("M", "T", "flat", 0.25, 0),
    "mug": ("H", "J", "txt", 1, 0),
    "mapH": ("H", "J", "both", 1, 0.6),
    "mapL": ("L", "J", "both", 1, 0.6),
    "formH": ("H", "J", "flat", 0.45, 0),
    "formL": ("L", "J", "flat", 0.45, 0),
    "zH": ("H", "J", "depth", 1, 0.6),
    "zL": ("L", "J", "depth", 1, 0.6),
    "plate": ("H", "W", "txt", 1, 0),
    "lateP": ("P", "T", "region", 1, 1),
    "lateM": ("M", "T", "region", 1, 1),
    "lateH": ("H", "J", "both", 1, 1),
    "lateL": ("L", "J", "both", 1, 1),
}


def files_for(arm):
    guide, _, mode, _, _ = RECIPE[arm]
    return [
        guide + "_" + k + ".png"
        for k in {
            "txt": (),
            "region": ("regions",),
            "flat": ("flat",),
            "line": ("line",),
            "depth": ("depth",),
            "both": ("regions", "depth"),
        }[mode]
    ]


def paint_graph(arm, seed):
    _, code, mode, denoise, end = RECIPE[arm]
    g = deepcopy(
        image_graph("E", seed, {k: f"cond_{k}_00001_.safetensors" for k in ("E", "N")})
    )
    g["6"]["inputs"]["conditioning_name"] = f"cond_{code}_00001_.safetensors"
    g["5"]["inputs"]["filename_prefix"] = f"c_{arm}_{seed}"
    g["8"]["inputs"]["denoise"] = denoise
    for i, filename in enumerate(files_for(arm)):
        g[str(15 + i)] = dict(class_type="LoadImage", inputs=dict(image=filename))
    if mode in ("line", "flat"):
        g["4"] = dict(
            class_type="VAEEncodeTiled",
            inputs=dict(
                pixels=["15", 0],
                vae=["3", 0],
                tile_size=384,
                overlap=64,
                temporal_size=64,
                temporal_overlap=8,
            ),
        )
    elif mode in ("region", "depth", "both"):
        adapter = read(ROOT / "tools/control-lock.json")
        g["17"] = dict(
            class_type="LoraLoaderModelOnly",
            inputs=dict(
                model=["1", 0],
                lora_name=adapter["file"].split("/")[-1],
                strength_model=1.0,
            ),
        )
        spec = dict(
            positive=["6", 0],
            negative=["7", 0],
            vae=["3", 0],
            strength=1.0,
            start_percent=0.0,
            end_percent=end,
        )
        if mode != "depth":
            spec.update(color_map=["15", 0])
        if mode != "region":
            spec.update(depth_map=["15" if mode == "depth" else "16", 0])
        g["18"] = dict(class_type="MOSSImageControl", inputs=spec)
        g["8"]["inputs"].update(model=["17", 0], positive=["18", 0], negative=["18", 1])
    return g
