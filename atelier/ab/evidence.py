"""Allowlisted outputs, signal tests, and sample checks independent of ComfyUI."""

import argparse
import numpy as np
from PIL import Image

from .graphs import cond_name
from .ledger import finished
from .session import WORK, check, digest, read, save, scoped, utc
from .tensors import array


def artifact(key):
    r = finished()[key]
    root = scoped(WORK / "attempts", r["folder"])
    target = scoped(root / "output", r["filename"])
    check(digest(target) == r["sha256"], "Artifact changed")
    return target


def result(key):
    p = artifact(key)
    return read(p.parent.parent / (key + ".result.json"))


def check_vision():
    errors = []
    info = dict(
        at=utc(),
        criteria="matching shape, fresh computation, changed signal > 10x repeat and at least 8 added tokens",
    )
    needed = ["paper", "repeat", "contrast", "paper_text"]
    if missing := (set(needed) - set(finished())):
        errors.append("Conditioning missing: " + str(sorted(missing)))
    else:
        marks = [result(k) for k in needed]
        check(all(x["fresh_encoding"] for x in marks), "Cached encoder")
        a, b, c, d = [array(artifact(k), "conditioning") for k in needed]
        info["shapes"] = {k: list(v.shape) for k, v in zip(needed, (a, b, c, d), strict=True)}
        if not (a.shape == b.shape == c.shape and a.shape[1] >= d.shape[1] + 8):
            errors.append("Image tokens not evidenced")
        else:
            repeat, contrast = [float(np.sqrt(np.mean((a - x) ** 2))) for x in [b, c]]
            info.update(
                repeat_rms=repeat, contrast_rms=contrast, extra_sequence_positions=a.shape[1] - d.shape[1]
            )
            if contrast <= max(1e-6, 10 * repeat):
                errors.append("Insensitive encoder")
        for k in needed:
            if digest(WORK / "cache/output" / cond_name(k)) != digest(artifact(k)):
                errors.append(k + " cache integrity")
    info.update(passed=not errors, errors=errors)
    save(WORK / "vision.json", info)
    print(info)


def probe_result():
    from .probe import locate

    items = {}
    controls = set()
    for arm, c in (("left", 320), ("right", 704)):
        key = f"P-{arm}-1729"
        if key not in finished():
            continue
        p = artifact(key)
        pos = locate(Image.open(p))
        a = result(key)["audit"]
        ctrl = a["positive"]["concat_latent_image"]["sha256"]
        controls.add(ctrl)
        m = a["masked_delta"]
        m_ok = m["inside"] > 0.002 and m["outside"] < 0.05 * m["inside"]
        items[arm] = dict(
            sha256=digest(p),
            target=c,
            position=pos,
            mask=m,
            mask_ok=m_ok,
            position_ok=bool(pos.get("found") and abs(pos["x"] - c) <= 128),
            control=ctrl,
        )
    masked = bool(items) and all(x["mask_ok"] for x in items.values())
    dx = None
    if len(items) == 2 and all(i["position_ok"] for i in items.values()):
        dx = items["right"]["position"]["x"] - items["left"]["position"]["x"]
    passed = bool(masked and len(controls) == 2 and dx is not None and dx >= 192)
    info = dict(at=utc(), items=items, masked=masked, delta_x=dx, passed=passed)
    save(WORK / "probe-result.json", info)
    print(info)


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("task", choices=["vision", "probe"])
    a = p.parse_args()
    {"vision": check_vision, "probe": probe_result}[a.task]()
