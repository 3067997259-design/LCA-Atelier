"""OpenRaster interchange subset. Stack is top first, pixels are 8-bit RGBA."""

import math
from dataclasses import dataclass
from io import BytesIO
from xml.etree import ElementTree as ET
from zipfile import ZIP_STORED, ZipFile

import numpy as np
from defusedxml import ElementTree as SafeTree
from PIL import Image

from .baseline import difference


@dataclass
class Layer:
    name: str
    image: Image.Image
    x: int = 0
    y: int = 0
    visible: bool = True
    opacity: float = 1.0


def bounds(size):
    w, h = size
    if not (1 <= w <= 8192 and 1 <= h <= 8192 and w * h <= 12_000_000):
        raise ValueError("Canvas too large or empty")


def render(size, layers):
    bounds(size)
    if not 1 <= len(layers) <= 32:
        raise ValueError("Invalid layer count")
    output = Image.new("RGBA", size)
    for layer in reversed(layers):
        if not 0 <= layer.opacity <= 1 or not math.isfinite(layer.opacity):
            raise ValueError("Bad opacity")
        if layer.visible:
            rgba = layer.image.convert("RGBA")
            if layer.opacity != 1:
                rgba.putalpha(rgba.getchannel("A").point(lambda a: round(a * layer.opacity)))
            output.alpha_composite(rgba, (layer.x, layer.y))
    return output


def png(image):
    stream = BytesIO()
    image.save(stream, format="PNG")
    return stream.getvalue()


def write_ora(path, size, layers):
    merged = render(size, layers)
    doc = ET.Element("image", w=str(size[0]), h=str(size[1]), version="0.0.3", name="Atelier")
    stack = ET.SubElement(doc, "stack")
    with ZipFile(path, "x", compression=ZIP_STORED) as z:
        z.writestr("mimetype", b"image/openraster")
        for i, layer in enumerate(layers):
            src = f"data/layer{i:02d}.png"
            ET.SubElement(
                stack,
                "layer",
                name=layer.name,
                src=src,
                x=str(layer.x),
                y=str(layer.y),
                opacity=str(layer.opacity),
                visibility="visible" if layer.visible else "hidden",
                **{"composite-op": "svg:src-over"},
            )
            z.writestr(src, png(layer.image.convert("RGBA")))
        z.writestr("stack.xml", ET.tostring(doc, encoding="utf-8", xml_declaration=True))
        z.writestr("mergedimage.png", png(merged))
        thumb = merged.copy()
        thumb.thumbnail((256, 256))
        z.writestr("Thumbnails/thumbnail.png", png(thumb))
    return merged


def read_ora(path):
    with ZipFile(path) as z:
        members = z.infolist()
        if (
            len(members) > 100
            or len(set(z.namelist())) != len(members)
            or sum(i.file_size for i in members) > 150_000_000
        ):
            raise ValueError("Unsupported archive")
        if z.read("mimetype") != b"image/openraster" or z.getinfo("stack.xml").file_size > 200000:
            raise ValueError("Unsupported ORA")
        doc = SafeTree.fromstring(z.read("stack.xml"), forbid_dtd=True)
        size = int(doc.attrib["w"]), int(doc.attrib["h"])
        bounds(size)
        stacks = doc.findall("stack")
        if doc.tag != "image" or len(stacks) != 1 or not 1 <= len(stacks[0]) <= 32:
            raise ValueError("Expected a flat stack")
        layers = []
        total = 0
        for el in stacks[0]:
            if (
                el.tag != "layer"
                or len(el)
                or el.get("composite-op", "svg:src-over") != "svg:src-over"
            ):
                raise ValueError("Only flat, normal raster layers are supported")
            src = el.attrib["src"]
            if (
                not src.startswith("data/")
                or ".." in src
                or "\\" in src
                or not src.endswith(".png")
            ):
                raise ValueError("Unexpected layer path")
            with Image.open(BytesIO(z.read(src))) as im:
                bounds(im.size)
                total += im.width * im.height
                if (
                    total > 55_000_000
                    or im.format != "PNG"
                    or im.mode not in ("RGBA", "RGB", "L", "LA")
                ):
                    raise ValueError("Unsupported layer data")
                image = im.convert("RGBA")
            visible = el.get("visibility", "visible")
            if visible not in ("hidden", "visible"):
                raise ValueError("Unexpected visibility")
            opacity = float(el.get("opacity", "1"))
            x, y = int(el.get("x", 0)), int(el.get("y", 0))
            if not 0 <= opacity <= 1 or max(abs(x), abs(y)) > 32768:
                raise ValueError("Unexpected placement")
            layers.append(
                Layer(el.get("name", ""), image, x, y, visible == "visible", opacity=opacity)
            )
    return size, layers


def protected_edit(base, candidate, mask):
    """Nonzero mask authorizes a change. All protected RGBA bytes must be preserved."""
    if base.size != candidate.size or base.size != mask.size or mask.mode != "L":
        raise ValueError("Canvas or mask mismatch")
    bounds(base.size)
    allowed = np.asarray(mask) > 0
    if not allowed.any() or allowed.all():
        raise ValueError("Need both a target and a protected area")
    base = base.convert("RGBA")
    candidate = candidate.convert("RGBA")
    overlay = candidate.copy()
    opacity = np.asarray(mask, dtype=np.uint16) * np.asarray(
        candidate.getchannel("A"), dtype=np.uint16
    )
    overlay.putalpha(Image.fromarray(((opacity + 127) // 255).astype(np.uint8)))
    rect = mask.getbbox()
    patch = Layer("候选修改", overlay.crop(rect), rect[0], rect[1])
    stack = [patch, Layer("原始底图", base)]
    final = render(base.size, stack)
    metrics = {
        "outside_raw": difference(base, candidate, allowed),
        "outside_final": difference(base, final, allowed),
        "inside_final": difference(base, final, ~allowed),
    }
    if metrics["outside_final"]["changed"] or not metrics["inside_final"]["changed"]:
        raise ValueError("Protected pixels changed or edit is empty")
    return stack, final, metrics


def heatmap(before, after):
    delta = np.abs(
        np.asarray(before.convert("RGBA"), dtype=np.int16)
        - np.asarray(after.convert("RGBA"), dtype=np.int16)
    ).max(axis=2)
    return Image.fromarray(np.minimum(255, delta * 6).astype("uint8"))
