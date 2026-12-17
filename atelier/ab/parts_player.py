"""Small offline reader for a known Atelier package, using Python 3.10+ and Pillow.

This reader uses original RGBA layers only. A PNG preview inside ORA is
neither opened nor a fallback. Run with --list to inspect the included cues.
"""

from __future__ import annotations
import argparse
import hashlib
import io
import json
from pathlib import Path
import re
from xml.etree import ElementTree as ET
from zipfile import ZipFile

from PIL import Image


def require(ok, message):
    if not ok:
        raise ValueError(message)


def sha(data):
    return hashlib.sha256(data).hexdigest()


def pixels(im):
    require(im.mode == "RGBA", "Expected RGBA")
    return sha(im.tobytes())


def catalog(root):
    data = json.loads((Path(root) / "sheet.json").read_text(encoding="utf8"))
    require(data["format"] == "QX-parts/1", "Wrong manifest")
    return data["plates"]


def load(root, key):
    library = catalog(root)
    require(key in library, "Unknown view")
    spec = library[key]
    require(re.fullmatch(r"[A-Za-z0-9-]{1,32}", key), "Invalid identifier")
    path = Path(root) / "plates" / (key + ".ora")
    require(not path.is_symlink() and path.stat().st_size <= 32000000, "Unexpected file")
    content = path.read_bytes()
    require(sha(content) == spec["sha256"], "Wrong source or damaged file")
    parts = Project(content, spec)
    require(pixels(parts.compose(parts.default)) == spec["default_rgba"], "Unexpected default drawing")
    return parts


class Project:
    """A validated, immutable set of source cutouts and exposure instructions."""

    def __init__(self, data, spec):
        require(sha(data) == spec["sha256"], "Wrong parent hash")
        self.spec = spec
        self.size = tuple(spec["size"])
        require(len(self.size) == 2 and all(0 < i <= 2048 for i in self.size), "Page limit")
        self.parts = {}
        self.default = []
        with ZipFile(io.BytesIO(data)) as archive:
            entries = archive.infolist()
            require(
                len(entries) <= 64 and sum(i.file_size for i in entries) < 96000000, "Unexpected package"
            )
            require(len(entries) == len({p.filename for p in entries}), "Duplicate ZIP member")
            require(archive.read("mimetype") == b"image/openraster", "Not an OpenRaster archive")
            xml = archive.read("stack.xml")
            require(len(xml) < 40000 and b"<!" not in xml, "Unexpected layer descriptor")
            doc = ET.fromstring(xml)
            require(
                doc.tag == "image" and (int(doc.get("w")), int(doc.get("h"))) == self.size, "Different size"
            )
            layers = doc.findall("./stack/layer")
            require(1 <= len(layers) <= 32, "Layer count")
            for layer in reversed(layers):
                name = layer.get("name")
                source = layer.get("src", "")
                require(
                    name and name not in self.parts and re.fullmatch(r"data/layer\d\d\.png", source),
                    "Bad layer",
                )
                require(
                    layer.get("composite-op") == "svg:src-over" and float(layer.get("opacity")) == 1,
                    "Unsupported blending",
                )
                x, y = int(layer.get("x")), int(layer.get("y"))
                with Image.open(io.BytesIO(archive.read(source))) as patch:
                    require(
                        patch.format == "PNG"
                        and x >= 0
                        and y >= 0
                        and x + patch.width <= self.size[0]
                        and y + patch.height <= self.size[1],
                        "Invalid placement",
                    )
                    decoded = patch.convert("RGBA")
                self.parts[name] = (decoded, (x, y))
                if layer.get("visibility") == "visible":
                    self.default.append(name)
        require(list(self.parts) == spec["layers"], "Unexpected layer order")
        require(self.default == spec["open"], "Default exposure differs")

    def compose(self, names):
        require(
            len(names) == len(set(names)) and set(names) <= self.parts.keys(),
            "Duplicated or unknown layers",
        )
        result = Image.new("RGBA", self.size)
        active = set(names)
        for name, (patch, xy) in self.parts.items():
            if name in active:
                result.alpha_composite(patch, xy)
        return result

    def selection(self, cue=None, *, eyes=None, mouth=None, wash=None):
        """Resolve a named state or exactly one gaze and one mouth."""
        spec = self.spec
        if cue is None and eyes is None and mouth is None:
            cue = spec["start"]
        if cue is not None:
            require(eyes is None and mouth is None, "Choose either a cue or a new pair")
            require(cue in spec["cues"], "Unknown cue")
            eyes, mouth = spec["cues"][cue]
        if eyes is None:
            eyes = spec["cues"][spec["start"]][0]
        if mouth is None:
            mouth = spec["cues"][spec["start"]][1]
        require(eyes in spec["eyes"] and mouth in spec["mouths"], "Unknown gaze or mouth")
        if wash is None:
            wash = spec["wash"]
        if isinstance(wash, str):
            wash = [] if wash == "none" else wash.split(",")
        require(
            len(wash) == len(set(wash)) and set(wash) <= spec["pigments"].keys(), "Incompatible colours"
        )
        names = list(spec["base"])
        names.extend(spec["eyes"][eyes])
        names.extend(spec["mouths"][mouth])
        for k in wash:
            options = spec["pigments"][k]
            names.extend(options.get(eyes, options.get("*", [])))
        require(len(set(names)) == len(names) and set(names) <= self.parts.keys(), "Conflicting parts")
        return names

    def pose(self, cue=None, **options):
        return self.compose(self.selection(cue, **options))


def main():
    root = Path(__file__).resolve().parent
    ap = argparse.ArgumentParser(description="Offline RGBA proof reader")
    ap.add_argument("view", nargs="?")
    ap.add_argument("cue", nargs="?")
    ap.add_argument("--list", action="store_true")
    ap.add_argument("--eyes")
    ap.add_argument("--mouth")
    ap.add_argument("--wash", help="none or a comma-separated list")
    ap.add_argument("--out", type=Path)
    args = ap.parse_args()
    if args.list or not args.view:
        for key, spec in catalog(root).items():
            if args.view and key != args.view:
                continue
            print(key, ", ".join(spec["cues"]))
            if args.view:
                print("eyes", ", ".join(spec["eyes"]))
                print("mouth", ", ".join(spec["mouths"]))
                print("wash", ", ".join(spec["pigments"]) or "none")
        return
    im = load(root, args.view).pose(args.cue, eyes=args.eyes, mouth=args.mouth, wash=args.wash)
    if args.out:
        dest = args.out.resolve()
        require(
            dest.suffix.lower() == ".png" and root not in dest.parents, "Save a new PNG outside the project"
        )
        with dest.open("xb") as f:
            im.save(f, format="PNG")
        with Image.open(dest) as stored:
            require(pixels(stored) == pixels(im), "Output check failed")
        print(dest)
    print(pixels(im))


if __name__ == "__main__":
    main()
