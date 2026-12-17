"""Preserve RGB even where the two immutable source planes are transparent."""

from pathlib import Path
import sys
import shutil

from PIL import Image

from ..common import verify
from ..canvas import read_ora
from .diagnostics import exact_graphite
from .session import WORK, save, digest, check, seal, source, utc
from .plates import save_ora, pixel_sha, changes


def restore(key):
    folder = WORK / ("flat" if key == "flat" else "value/" + key)
    stem = "flat" if key == "flat" else "value"
    verify(folder)
    artifact = folder / (stem + ".ora")
    old = exact_graphite(artifact)
    check(old["visible_diff_px"] == 0, "Not limited to invisible data")
    dst = WORK / "fullcanvas" / key
    dst.mkdir(parents=True)
    size, layers = read_ora(artifact)
    stack = []
    full = {"80 · original graphite": "ink", "90 · construction (off)": "blue"}
    for layer in layers[::-1]:
        sheet = Image.new("RGBA", size)
        sheet.paste(layer.image, (layer.x, layer.y))
        if layer.name in full:
            plane = Image.open(source(full[layer.name])).convert("RGBA")
            check(
                pixel_sha(
                    plane.crop(
                        (layer.x, layer.y, layer.x + layer.image.width, layer.y + layer.image.height)
                    )
                )
                == pixel_sha(layer.image),
                "Ink inside bbox changed",
            )
            sheet = plane
        stack.append((layer.name, sheet, layer.visible))
    restored = save_ora(dst, stem, stack, full_extent=full)
    after = exact_graphite(dst / (stem + ".ora"))
    check(after["exact"], "Full canvas mismatch")
    reopened = read_ora(dst / (stem + ".ora"))[1]
    for layer in reopened:
        if layer.name in full:
            check(
                pixel_sha(layer.image) == pixel_sha(Image.open(source(full[layer.name]))),
                "Source bytes changed",
            )
    check(not changes(restored, Image.open(folder / (stem + ".png"))).any(), "Visible pixels changed")
    save(
        dst / "fix.json",
        dict(
            at=utc(),
            key=key,
            before=old,
            after=after,
            parent_ora=digest(artifact),
            merged_pixel_diff=0,
            ink_exact=True,
            blue_exact=True,
        ),
    )
    for module in ("fullcanvas", "plates", "diagnostics"):
        shutil.copyfile(Path(__file__).with_name(module + ".py"), dst / (module + ".py"))
    seal(dst)
    print(key, old["rgba_diff_px"], after["rgba_diff_px"], "visible difference 0")


if __name__ == "__main__":
    for key in sys.argv[1:]:
        restore(key)
