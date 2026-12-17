"""Anonymous close inspection. Read only the unlabelled image files.
The answer key and any method-specific images are intentionally not inputs.
"""

import re
import shutil
import sys

from PIL import Image, ImageDraw, ImageFont

from .session import WORK, check, save, seal, utc
from .plates import pixel_sha


def build(group):
    src = WORK / "anon" / group
    check((src / "SHA256.json").is_file(), "Incomplete anonymous sheet")
    origin = Image.open(src / "source.png").convert("RGB")
    size = origin.size
    candidates = sorted(p for p in src.glob("*.png") if re.fullmatch("[A-Z]{1,2}[0-9]{2}", p.stem))
    check(len(candidates) >= 2, "Missing images")
    if group in ("glance", "think"):
        check(size == (300, 300), "Expected registered square")
        frame = (0, 0, 300, 300)
        scale = 2
    elif group in ("eyes", "relief"):
        # Same crop for all. Cover the whole original head, including the jaw.
        if size == (649, 765):
            frame = (90, 60, 471, 408)
            scale = 2
        else:
            frame = (92, 100, size[0] - 92, size[1] - 100)
            scale = 1
    else:
        raise ValueError("Unknown compare task")
    out = WORK / "review-boards" / group
    out.mkdir(parents=True)
    items = [(p.stem, Image.open(p).convert("RGB")) for p in candidates]
    for _, shot in items:
        check(shot.size == size, "Mismatched registered picture")
    a, b, c, d = frame
    w, h = (c - a) * scale, (d - b) * scale
    scope = {}
    font = ImageFont.truetype("C:/Windows/Fonts/consolab.ttf", 22)
    for i in range(0, len(items), 2):
        batch = [("BASE", origin)] + items[i : i + 2]
        idx = 1 + i // 2
        plate = Image.new("RGB", ((w + 12) * len(batch) + 12, h + 56), (244, 243, 238))
        pen = ImageDraw.Draw(plate)
        for col, (k, image) in enumerate(batch):
            x = 12 + (w + 12) * col
            paint = image.crop(frame).resize((w, h), Image.Resampling.LANCZOS)
            plate.paste(paint, (x, 12))
            pen.text((x + 4, h + 21), k, font=font, fill=(39, 74, 73))
            scope[k] = dict(frame=idx, digest=pixel_sha(image))
        plate.save(out / f"pair-{idx}.png")
    shutil.copyfile(__file__, out / "procedure.py")
    save(out / "layout.json", dict(at=utc(), group=group, box=frame, zoom=scale, sheets=scope))
    seal(out)
    print(group, len(items), "candidates")


if __name__ == "__main__":
    for group in sys.argv[1:]:
        build(group)
