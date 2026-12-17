"""Offline recipes. Compiling a graph cannot launch ComfyUI."""

import json
import math
from .recipes import compile_profile, PROMPT, SEEDS
from .stage import sample, object_boxes

SUMMARY = (
    "Quiet afternoon by a window. A pastel illustration with delicate colored pencil outlines "
    "and soft warm daylight. High oblique view of a light maple desktop. The entire book and "
    "bookmark rest flat on the tabletop, side by side with a clear strip of bare wood between them. "
    "Both are completely in frame. No people or lettering."
)
BOOK = (
    "One open book with blank ivory pages, a visible central fold and a thin cover. "
    "The spine runs away from the viewer."
)
MARK = (
    "One narrow, pale gray rectangular paper bookmark, shorter than a page, parallel to the spine. "
    "Exactly one small circular hole near its top reveals the wood below."
)
TAGS = {
    "medium": ["pastel colors", "colored pencil", "colored lineart"],
    "view": ["from above", "still life"],
    "environment": ["window", "afternoon", "sunlight", "wooden desk", "maple wood"],
    "book": ["open book", "blank pages", "ivory paper"],
    "bookmark": [
        "one paper bookmark",
        "light gray",
        "rectangular",
        "single punched hole near top",
    ],
    "relationship": ["side by side", "gap between book and bookmark", "fully on table"],
    "exclude": ["no humans", "no text"],
}
NEGATIVE = "text, watermark, people, extra bookmarks"
# R changes only box coordinates relative to E. No side words in the captions.
ARMS = ("C", "E", "R", "B", "D", "A")
FULL = " ".join([SUMMARY, BOOK, MARK])
TAG_STRING = ", ".join(s for group in TAGS.values() for s in group)
TEXT = {
    "A": PROMPT,
    "B": TAG_STRING,
    "C": FULL,
    "D": TAG_STRING + ". " + FULL,
    "N": NEGATIVE,
}


def box_inputs(scene):
    b = object_boxes(scene)
    boxes = []
    for name, desc in [("book", BOOK), ("bookmark", MARK)]:
        x0, y0, x1, y1 = b[name]
        if not (
            0 <= x0 < x1 <= scene["canvas"][0] and 0 <= y0 < y1 <= scene["canvas"][1]
        ):
            raise ValueError("Box leaves canvas")
        boxes.append(
            dict(
                x=x0,
                y=y0,
                width=x1 - x0,
                height=y1 - y0,
                metadata={"type": "obj", "desc": desc},
            )
        )
    return boxes


def expected_layout(scene):
    """Independent prediction of the 1000-grid round trip used by ComfyUI's two layout nodes."""
    w, h = scene["canvas"]
    items = []
    for b in box_inputs(scene):
        u, v = b["x"] / w, b["y"] / h
        edges = (v, u, v + b["height"] / h, u + b["width"] / w)
        bbox = []
        for i, (fraction, size) in enumerate(zip(edges, (h, w, h, w))):
            grid = round(fraction * 1000)
            value = (math.floor if i < 2 else math.ceil)(grid * size / 1000)
            bbox.append(value - size // 2)
        items.append(dict(label="object", caption=b["metadata"]["desc"], bbox=bbox))
    return dict(
        summary=dict(caption=SUMMARY),
        items=items,
        bbox_coord_space="abs_centralized",
        bbox_format="yxyx",
    )


def layout_nodes(scene):
    w, h = scene["canvas"]
    return {
        "10": dict(
            class_type="CreateBoundingBoxes",
            inputs=dict(
                width=w, height=h, editor_state={"__value__": box_inputs(scene)}
            ),
        ),
        "11": dict(
            class_type="MOSSImageLayoutPrompt",
            inputs=dict(
                prompt=SUMMARY, element=["10", 2], width=w, height=h, character_boxes=""
            ),
        ),
        "12": dict(class_type="PreviewAny", inputs=dict(source=["11", 0])),
    }


def plan():
    return dict(
        schema="atelier.bookmark/2",
        seeds=list(SEEDS),
        tags=TAGS,
        arms=list(ARMS),
        negative=NEGATIVE,
        notes="Agent-written captions. No automatic LLM rewrite.",
        prompts={
            **TEXT,
            "E": expected_layout(sample()),
            "R": expected_layout(sample("left")),
        },
        layouts={"E": sample(), "R": sample("left")},
    )


def text_graph(arm):
    graph, _ = compile_profile("moss", SEEDS[0])
    clip = graph["2"]
    clip["inputs"]["device"] = "cpu"
    nodes = {"2": clip, "6": graph["6"]}
    if arm in ("E", "R"):
        nodes.update(layout_nodes(sample("left" if arm == "R" else "right")))
        nodes["6"]["inputs"]["text"] = ["11", 0]
    else:
        nodes["6"]["inputs"]["text"] = TEXT[arm]
    nodes["13"] = dict(
        class_type="SaveConditioning",
        inputs=dict(conditioning=["6", 0], filename_prefix="cond_" + arm),
    )
    return nodes


def image_graph(arm, seed, files):
    if arm not in ARMS or seed not in SEEDS:
        raise ValueError("Not an experiment job")
    nodes, _ = compile_profile("moss", seed)
    del nodes["2"]
    for key, code in (("6", arm), ("7", "N")):
        name = files[code]
        if name != f"cond_{code}_00001_.safetensors":
            raise ValueError("Unexpected conditioning filename")
        nodes[key] = dict(
            class_type="ConditioningLoader", inputs=dict(conditioning_name=name)
        )
    nodes["9"]["class_type"] = "VAEDecodeTiled"
    nodes["9"]["inputs"].update(
        tile_size=384, overlap=64, temporal_size=64, temporal_overlap=8
    )
    nodes["5"]["inputs"]["filename_prefix"] = f"paper_{arm}_{seed}"
    return nodes


def check_preview(arm, outputs):
    if arm not in ("E", "R"):
        return
    if json.loads(outputs["12"]["text"][0]) != expected_layout(
        sample("left" if arm == "R" else "right")
    ):
        raise ValueError("Native layout and independent prediction differ")
