"""Offline scene editor and drawing handoff."""

import json
from pathlib import Path

from .geometry import LABELS, LIMITS
from .desk import layout_workflow
from .prompting import plan


def make_editor(folder, scene):
    template = Path(__file__).with_name("desk.html").read_text(encoding="utf8")
    data = dict(
        original=scene,
        labels=LABELS,
        limits=LIMITS,
        workflow=layout_workflow(scene),
        plan=plan(),
        native=(folder / "desk.kra").exists(),
    )
    payload = json.dumps(
        data, ensure_ascii=False, allow_nan=False, separators=(",", ":")
    ).replace("<", r"\u003c")
    with (folder / "index.html").open("x", encoding="utf8") as h:
        h.write(template.replace("/*PAYLOAD*/", payload))
