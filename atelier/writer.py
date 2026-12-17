"""Author-controlled MOSS prompt workbench. No remote calls and no inference."""

from pathlib import Path
import json
import re

from .common import read, digest, save, seal, new_run, verify
from .desk import load_scene, layout_workflow
from .geometry import audit
from .prompting import SUMMARY, BOOK, MARK, TAGS, NEGATIVE, expected_layout, box_inputs
from .recipes import TEMPLATES, PROMPT
from .stage import sample

TERMS = Path(__file__).with_name("terms.json")
TITLES = {"A": "简短描述", "B": "标签", "C": "完整描述", "D": "标签与描述", "E": "版式"}


def default_brief():
    return dict(
        short=PROMPT,
        summary=SUMMARY,
        book=BOOK,
        bookmark=MARK,
        tags=[t for row in TAGS.values() for t in row],
        negative=NEGATIVE,
    )


def validate_brief(obj):
    if type(obj) is not dict or set(obj) != set(default_brief()):
        raise ValueError("Missing or unknown prompt fields")
    if type(obj["tags"]) is not list or not 1 <= len(obj["tags"]) <= 96:
        raise ValueError("Expected 1..96 tags")

    def check(text, limit, optional=False):
        if (
            type(text) is not str
            or len(text) > limit
            or (not optional and not text.strip())
        ):
            raise ValueError("Invalid or empty phrase")
        if re.search(r"[\x00-\x08\x0b\x0c\x0e-\x1f]", text):
            raise ValueError("Unexpected controls")

    for k, v in obj.items():
        if k != "tags":
            check(v, 2400, k == "negative")
    for text in obj["tags"]:
        check(text, 96)
        if any(ch in text for ch in ",，\r\n"):
            raise ValueError("Expected a single phrase per tag")
    keys = [t.strip().casefold() for t in obj["tags"]]
    if len(set(keys)) != len(keys):
        raise ValueError("Duplicate tag")
    return {
        k: (v.strip() if isinstance(v, str) else [s.strip() for s in v])
        for k, v in obj.items()
    }


def compile_brief(brief, scene, mode):
    if mode not in TITLES:
        raise ValueError("Unsupported variant")
    brief = validate_brief(brief)
    graph = layout_workflow(scene)
    tags = ", ".join(brief["tags"])
    full = " ".join(brief[k] for k in ("summary", "book", "bookmark"))
    graph["7"]["inputs"]["text"] = brief["negative"]
    if mode == "E":
        graph["11"]["inputs"]["prompt"] = brief["summary"]
        positive = expected_layout(scene)
        positive["summary"]["caption"] = brief["summary"]
        boxes = graph["10"]["inputs"]["editor_state"]["__value__"]
        for i, k in enumerate(("book", "bookmark")):
            boxes[i]["metadata"]["desc"] = brief[k]
            positive["items"][i]["caption"] = brief[k]
    else:
        for n in ("10", "11", "12"):
            del graph[n]
        positive = {"A": brief["short"], "B": tags, "C": full, "D": tags + ". " + full}[
            mode
        ]
        graph["6"]["inputs"]["text"] = positive
    return dict(mode=mode, positive=positive, negative=brief["negative"], graph=graph)


def source_info():
    variants = {}
    for name in ("image_moss_image_t2i", "image_moss_image_t2i_bboxes"):
        path = TEMPLATES / (name + ".json")
        doc = read(path)
        group = next(
            g
            for g in doc["definitions"]["subgraphs"]
            if any(i.get("label") == "enable_prompt_enhancer" for i in g["inputs"])
        )
        inst = next(n for n in doc["nodes"] if n["type"] == group["id"])
        info = {
            k.get("label", k["name"]): v
            for k, v in zip(group["inputs"], inst["widgets_values"])
        }
        node_types = {n["type"] for n in doc["nodes"] + group["nodes"]}
        variants[name] = dict(
            template_sha256=digest(path),
            enhancer=info["enable_prompt_enhancer"],
            slg=info.get("SLG"),
            has_native_layout={"MOSSImageLayoutPrompt", "CreateBoundingBoxes"}
            <= node_types,
            has_lm_rewrite="TextGenerateV2" in node_types,
            prefilled_character_boxes=[
                str(n["widgets_values"][-1])
                for n in doc["nodes"]
                if n["type"] == "MOSSImageLayoutPrompt"
            ],
        )
    return variants


def create(folder, scene, brief):
    if not audit(scene)["ok"]:
        raise ValueError("Drawing must be valid before compiling")
    brief = validate_brief(brief)
    base = layout_workflow(scene)
    payload = dict(
        brief=brief,
        layout=expected_layout(scene),
        scene=scene,
        graph=base,
        titles=TITLES,
        terms=read(TERMS),
    )
    template = Path(__file__).with_name("writer.html").read_text(encoding="utf8")
    packed = json.dumps(
        payload, ensure_ascii=False, separators=(",", ":"), allow_nan=False
    ).replace("<", r"\u003c")
    with (folder / "writer.html").open("x", encoding="utf8") as f:
        f.write(template.replace("/*PAYLOAD*/", packed))
    save(folder / "brief.json", brief)
    save(folder / "templates.json", source_info())
    for key in TITLES:
        compiled = compile_brief(brief, scene, key)
        save(folder / f"prompt-{key}.api.json", compiled.pop("graph"))
        save(folder / f"prompt-{key}.json", compiled)
    # Agent-facing coordinates before the native 1000-grid quantization.
    draft = {
        "summary": {"caption": brief["summary"]},
        "items": [],
        "width": scene["canvas"][0],
        "height": scene["canvas"][1],
        "bbox_format": "xyxy",
        "bbox_coord_space": "abs",
    }
    for i, b in enumerate(box_inputs(scene)):
        x, y = b["x"], b["y"]
        draft["items"].append(
            dict(
                label="object",
                caption=brief[("book", "bookmark")[i]],
                bbox=[x, y, x + b["width"], y + b["height"]],
            )
        )
    save(folder / "layout-draft.json", draft)


def prepare(args):
    scene = load_scene(args.scene) if args.scene else sample()
    brief = load_scene(args.brief) if args.brief else default_brief()
    validate_brief(brief)
    if not audit(scene)["ok"]:
        raise ValueError("Check the drawing first")
    folder = new_run("02-prompts")
    save(folder / "scene.json", scene)
    create(folder, scene, brief)
    seal(folder)
    verify(folder)
    print(folder / "writer.html", "offline only")


def options(commands):
    sub = commands.add_parser("prompts")
    sub.add_argument("--brief", type=Path)
    sub.add_argument("--scene", type=Path)
    sub.set_defaults(run=prepare)
