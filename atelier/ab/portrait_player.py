"""Open a supplied, known-hash Atelier portrait ORA. Uses only Pillow and the standard library.

Example from the corrected portrait folder, saving to a new path outside the trial:
python replay.py A2-Q1-2718 relief D:/outputs/a-new-file.png
No edits are made to the archive, and no merged image is read.
"""

from hashlib import sha256
from io import BytesIO
from pathlib import Path
from xml.etree import ElementTree
from zipfile import ZipFile
import argparse
import json
import re

from PIL import Image

READING = {"page left", "page centre", "page right"}
CLOSED = {"quiet lids", "soft lids", "happy lids"}
SPOKEN = {"lip air", "lip sigh", "lip smile", "lip speak"}
CUES = {"soft cheek", "release brow"}

STATES = {
    "listen": (),
    "first": ("under lids", "page left"),
    "down": ("under lids", "page centre"),
    "last": ("under lids", "page right"),
    "blink": ("under lids", "quiet lids"),
    "air": ("under lids", "soft lids", "lip air"),
    "relief": ("under lids", "soft lids", "release brow", "soft cheek", "lip sigh"),
    "rest": ("under lids", "soft lids", "release brow", "soft cheek", "lip smile"),
    "warm": ("under lids", "happy lids", "release brow", "soft cheek", "lip smile"),
    "small_smile": ("lip smile",),
    "reply": ("lip speak",),
    "reading_smile": ("under lids", "page centre", "lip smile"),
}


def require(ok, message):
    if not ok:
        raise ValueError(message)


def signature(image):
    return sha256(image.convert("RGBA").tobytes()).hexdigest()


def check_selection(names):
    valid = READING | CLOSED | SPOKEN | CUES | {"under lids"}
    parts = set(names)
    require(parts <= valid and len(names) == len(parts), "Invalid parts")
    require(len(parts & (READING | CLOSED)) <= 1, "Conflicting gaze and lids")
    require(("under lids" in parts) == bool(parts & (READING | CLOSED)), "Eye ground mismatch")
    require(len(parts & SPOKEN) <= 1, "Conflicting mouths")
    require(not parts & CUES or bool(parts & CLOSED), "Mismatched cheek/eyebrow gesture")


def unroll(path, archive, parent):
    """Only use this reader with its own checksummed local projects."""
    p = Path(path)
    require(
        p.stat().st_size < 48_000_000 and sha256(p.read_bytes()).hexdigest() == archive, "Archive changed"
    )
    base = None
    layers = {}
    with ZipFile(p) as z:
        require(sum(i.file_size for i in z.infolist()) < 48_000_000, "Unexpected archive size")
        xml = z.read("stack.xml")
        require(len(xml) < 24000 and b"<!" not in xml, "Unexpected stack")
        top = ElementTree.fromstring(xml)
        require(
            top.tag == "image" and (int(top.get("w")), int(top.get("h"))) == (1024, 1024),
            "Unexpected canvas",
        )
        for layer in reversed(top.findall("./stack/layer")):
            src = layer.get("src")
            require(re.fullmatch(r"data/layer[0-9][0-9]\.png", src) is not None, "Unexpected payload")
            image = Image.open(BytesIO(z.read(src)))
            x, y = int(layer.get("x")), int(layer.get("y"))
            require(
                x >= 0 and y >= 0 and x + image.width <= 1024 and y + image.height <= 1024,
                "Bad layer position",
            )
            name = layer.get("name")
            if name == "parent":
                require(
                    base is None and image.size == (1024, 1024) and signature(image) == parent,
                    "Different parent",
                )
                base = image.convert("RGBA")
            else:
                require(name not in layers and base is not None, "Invalid order or duplicate layer")
                layers[name] = (image.convert("RGBA"), (x, y))
    require(set(layers) == {n for seq in STATES.values() for n in seq}, "Missing/extra content")
    return base, layers


def reconstruct(project, names):
    check_selection(names)
    base, parts = project
    output = base.copy()
    for k, (src, xy) in parts.items():
        if k in names:
            output.alpha_composite(src, xy)
    return output


def replay(path, action):
    folder = Path(path)
    record = json.loads((folder / "cast.json").read_text("utf8"))
    project = unroll(folder / "acting.ora", record["archive"], record["parent"])
    image = reconstruct(project, STATES[action])
    require(signature(image) == record["steps"][action]["rendered"], "State hash mismatch")
    return image


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("drawing")
    parser.add_argument("action", choices=tuple(STATES))
    parser.add_argument("new_png", type=Path)
    args = parser.parse_args()
    require(re.fullmatch(r"A2-Q[012]-(1729|2718|3141)", args.drawing) is not None, "Unknown drawing")
    require(args.new_png.suffix.lower() == ".png", "Choose a PNG filename")
    root = Path(__file__).resolve().parent
    require(root not in args.new_png.resolve().parents, "Write outside the archive")
    frame = replay(root / args.drawing, args.action)
    with args.new_png.open("xb") as fp:
        frame.save(fp, format="PNG")
    print(args.new_png, signature(frame))
