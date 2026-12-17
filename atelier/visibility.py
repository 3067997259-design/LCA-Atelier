"""Compare two legal drafts without sending either to the model."""

from pathlib import Path
import json
from .stage import object_boxes
from .transfer import canonical


def compare_drafts(before, after, brief_a=None, brief_b=None, mode="E"):
    from .writer import compile_brief, default_brief

    first = default_brief() if brief_a is None else brief_a
    second = first if brief_b is None else brief_b
    a = compile_brief(first, before, mode)
    b = compile_brief(second, after, mode)
    changes = []

    def identify(p, q, key):
        if isinstance(p, dict) and isinstance(q, dict):
            for k, v in p.items():
                identify(v, q[k], f"{key}.{k}")
        elif p != q:
            changes.append(key)

    identify(before, after, "scene")
    identify(first, second, "brief")
    # Sampler, seed and unmodified model choices are fixed by compile_brief.
    text = (a["positive"], a["negative"]) != (b["positive"], b["negative"])
    canvas = before["canvas"] != after["canvas"]
    same_boxes = object_boxes(before) == object_boxes(after)
    same_api = canonical(a["graph"]) == canonical(b["graph"])
    why = "unchanged"
    if changes:
        if text or canvas:
            why = "model_inputs_changed"
        elif mode != "E":
            why = "not_in_selected_prompt"
        elif same_api:
            why = "change_missing_from_workflow"
        else:
            why = "same_condition_after_quantization"
    return dict(
        mode=mode,
        edits=changes,
        screen_boxes_identical=same_boxes,
        positive_identical=a["positive"] == b["positive"],
        negative_identical=a["negative"] == b["negative"],
        full_graph_identical=same_api,
        model_input_changed=text or canvas,
        change_class=why,
        automatic_action="none",
        guidance="Review the geometry and explicitly pass or preserve missing details before resampling."
        if changes and not text and not canvas
        else "Input comparison only. No output guarantee.",
    )


def compare_cli(args):
    from .desk import load_scene

    result = compare_drafts(
        load_scene(args.before),
        load_scene(args.after),
        load_scene(args.brief_before) if args.brief_before else None,
        load_scene(args.brief_after) if args.brief_after else None,
        args.mode,
    )
    print(json.dumps(result, ensure_ascii=False, indent=2))


def options(commands):
    p = commands.add_parser("compare-drafts")
    p.add_argument("--before", type=Path, required=True)
    p.add_argument("--after", type=Path, required=True)
    p.add_argument("--brief-before", type=Path)
    p.add_argument("--brief-after", type=Path)
    p.add_argument("--mode", choices=list("ABCDE"), default="E")
    p.set_defaults(run=compare_cli)
