"""Recipe for two original, non-portrait test swatches. No source images or model calls."""
from hashlib import sha256
from pathlib import Path
import json
from PIL import Image, ImageDraw

folder = Path(__file__).resolve().parent
assets = {}
for key, label, revision, role, fill in (
    ("qingxi-q2", "晴汐 · 服装", "q2", "subject", "#429E9D"),
    ("library-wide", "图书馆 · 全景", "wide-1", "place", "#A95B44"),
):
    image = Image.new("RGB", (192, 120), fill)
    draw = ImageDraw.Draw(image)
    cream = "#FFF2D4"
    if role == "subject":
        draw.polygon([(70, 19), (122, 19), (122, 101), (96, 81), (70, 101)], fill=cream)
        draw.polygon([(95, 30), (100, 46), (111, 51), (100, 54), (95, 69),
                      (91, 54), (80, 51), (91, 46)], fill=fill)
    else:
        for i, height in enumerate([52, 71, 57, 62]):
            x = 53 + i * 22
            draw.rounded_rectangle((x, 91 - height, x + 14, 91), 3, fill=cream)
            draw.line((x + 3, 98 - height, x + 11, 98 - height), fill, 2)
        draw.line((32, 98, 160, 98), cream, 3)
    path = folder / (key + ".png")
    if path.exists():
        raise SystemExit("目标已存在，拒绝覆盖")
    image.save(path, "PNG")
    assets[key] = dict(id=key, label=label, role=role, version=revision,
                       sha256=sha256(path.read_bytes()).hexdigest(), swatch=fill)
with (folder / "assets.json").open("x", encoding="utf-8") as f:
    json.dump(assets, f, ensure_ascii=False, indent=2)
    f.write("\n")
