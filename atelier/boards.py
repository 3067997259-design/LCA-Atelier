"""Optional editable E/R review boards. Keep raw candidates and layout evidence separate."""

from PIL import Image, ImageDraw
from .canvas import Layer, read_ora, render, write_ora
from .common import digest
from .demo import layer_change_counts
from .desk import wireframe
from .judging import targets
from .stage import sample


def frame(size, boxes, color):
    im = Image.new("RGBA", size)
    draw = ImageDraw.Draw(im)
    for box in boxes:
        if box is not None:
            a, b, x, y = box
            draw.rectangle((a, b, x - 1, y - 1), outline=color, width=3)
    return im


def board(folder, tag, raw_image, row):
    arm = tag[0]
    if arm not in ("E", "R"):
        raise ValueError("A guide is defined only for a layout arm")
    scene = sample("right" if arm == "E" else "left")
    size = tuple(scene["canvas"])
    if raw_image.size != size:
        raise ValueError("Wrong artboard")
    pixels = raw_image.convert("RGBA")
    stack = []
    if row and any(row["boxes"]):
        stack.append(
            Layer(
                "目测外接框 · 红色", frame(size, row["boxes"], "#b03f29"), visible=False
            )
        )
    stack.extend(
        [
            Layer(
                "送入模型的目标框 · 绿色",
                frame(size, targets(arm), "#057765"),
                visible=False,
            ),
            Layer(
                "设计结构线 · 仅供核对", wireframe(scene, ink="#8533ad"), visible=False
            ),
            Layer("原始成图 · " + tag, pixels),
        ]
    )
    path = folder / f"{tag}.ora"
    flat = write_ora(path, size, stack)
    actual, restored = read_ora(path)
    if (
        size != actual
        or flat.tobytes() != pixels.tobytes()
        or render(size, restored).tobytes() != pixels.tobytes()
    ):
        raise ValueError("Default candidate view changed")
    drift = layer_change_counts(size, stack, restored)
    if any(drift):
        raise ValueError("Review layers changed")
    return dict(
        path="boards/" + path.name,
        layers=[s.name for s in stack],
        changed_pixels=drift,
        sha256=digest(path),
    )


def boards(folder, report):
    from .comparison import paper_path

    dest = folder / "boards"
    dest.mkdir()
    out = {}
    for t, r in report["measurements"]["pictures"].items():
        if t[0] in ("E", "R"):
            with Image.open(paper_path(r)) as img:
                out[t] = board(dest, t, img, report["scores"]["results"].get(t))
    return out
