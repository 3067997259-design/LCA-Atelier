"""Optical alignment, local corrections and separately labelled structural synthesis.
The optical checks are measurements of projected edges, not a 3D reconstruction of a photo.
"""

from pathlib import Path
import numpy as np
import cv2 as cv
from PIL import Image
from .common import read, save, digest
from .canvas import Layer, read_ora, write_ora, render, protected_edit, heatmap
from .draw3 import material_layers, cast_shadow, mask_image
from .tracer import DESK, OUTER, LOOP, RIM, TEA, SHAFT, BOWL, INF
from .vessel import Table
from .paper_fix import SIZE, dilate, blend
from .sight import rgb

# Fixed before mug sampling. A strong match requires each component, not an aggregate score.
MIN_EDGE = {
    "silhouette": 0.77,
    "rim": 0.69,
    "handle": 0.74,
    "spoon": 0.76,
    "liquid": 0.64,
}
MAX_GHOST = 0.22
RADIUS = 6


def target_data(folder, code):
    if code not in ("H", "L"):
        raise ValueError("Unknown view")
    s = Table.load(read(folder / (code + ".json"))["scene"])
    with np.load(folder / (code + "_geometry.npz"), allow_pickle=False) as a:
        m = {k: a[k] for k in ("id", "spoon_z", "normal", "depth", "back_id")}
    with Image.open(folder / (code + "_flat.png")) as im:
        flat = im.convert("RGB")
    return s, m, flat


def edge(mask):
    a = np.uint8(mask)
    return cv.erode(a, np.ones((3, 3), np.uint8)) < a


def grow(mask, n):
    return dilate(np.uint8(mask), n) > 0


def projection(m):
    ids = m["id"]
    cup = (ids >= OUTER) & (ids <= LOOP)
    spoon = (ids == BOWL) | (ids == SHAFT)
    metal_all = m["spoon_z"] < INF / 2
    item = ids > DESK
    body = cup & (ids != LOOP)
    fields = dict(
        silhouette=edge(body) & ~grow((ids == LOOP) | spoon, 5),
        rim=edge(ids == RIM) & ~grow(spoon, 4),
        handle=edge(ids == LOOP) & ~grow(body, 5),
        spoon=edge(spoon),
        liquid=edge(ids == TEA) & ~grow(spoon, 5),
    )
    seen = np.logical_or.reduce(list(fields.values()))
    # An isolated-spoon silhouette seen through an opaque cup/tea is a negative witness.
    fields["buried"] = edge(metal_all) & ~spoon & item & ~grow(seen, 12)
    return fields


def evidence(rgb_array):
    smooth = cv.GaussianBlur(rgb_array, (5, 5), 0.89)
    # Require connected curves so a single noisy pixel does not count as an edge.
    contours = cv.Canny(smooth, 25, 63, L2gradient=True)
    ct, labels, stats, _ = cv.connectedComponentsWithStats(contours, 8)
    accept = stats[:, cv.CC_STAT_AREA] >= 16
    accept[0] = False
    keep = accept[labels]
    dist = cv.distanceTransform(np.uint8(~keep), cv.DIST_L2, 5)
    return dist, keep


def optical(image, m):
    data = rgb(image)
    dist, _ = evidence(data)
    tests = projection(m)
    score = {}
    for key, mask in tests.items():
        vals = dist[mask]
        score[key] = dict(
            pixels=len(vals),
            fraction=round(
                float((vals <= (3 if key == "buried" else RADIUS)).mean()), 5
            )
            if len(vals)
            else None,
            p90=round(float(np.percentile(vals, 90)), 2) if len(vals) else None,
        )
    bad = [
        k
        for k, v in MIN_EDGE.items()
        if score[k]["pixels"] < 25 or score[k]["fraction"] < v
    ]
    if score["buried"]["pixels"] < 35 or score["buried"]["fraction"] > MAX_GHOST:
        bad.append("buried")
    return dict(pass_edges=not bad, bad=bad, scores=score)


def structural_texture(source, flat, m):
    """Transfer restrained local paper grain and reflected colour, never object positions."""
    guide = rgb(flat)
    source = rgb(source)
    base = guide.astype(np.float32)
    # Suppress donor silhouettes. Only fine frequencies + a small, clipped low-pass residual.
    smooth = cv.GaussianBlur(source, (0, 0), 1.5)
    detail = np.clip(source.astype(np.float32) - smooth, -7, 7)
    colour = cv.resize(
        cv.resize(source, (24, 24), interpolation=cv.INTER_AREA),
        SIZE,
        interpolation=cv.INTER_CUBIC,
    )
    residual = np.clip(colour.astype(np.float32) - base, -38, 38)
    ids = m["id"]
    inner = np.zeros_like(ids, bool)
    for k in range(OUTER, SHAFT + 1):
        inner |= cv.erode(np.uint8(ids == k), np.ones((7, 7), np.uint8)) > 0
    weight = cv.GaussianBlur(inner.astype(np.float32), (7, 7), 1.2)[:, :, None]
    # Strong donor edges can otherwise re-engrave a second stripe or even
    # the continuation of a spoon underneath an explicitly opaque surface.
    _, donor_edges = evidence(source)
    safe = cv.GaussianBlur((~grow(donor_edges, 3)).astype(np.float32), (9, 9), 1.9)
    weight *= safe[:, :, None]
    weight[ids == TEA] = 0.0
    return np.uint8(
        np.clip(base + weight * (detail * 1.16 + residual * 0.38) + 0.5, 0, 255)
    )


def fix(image, m, flat, protect=None, max_passes=2):
    if type(max_passes) is not int or max_passes not in (0, 1, 2):
        raise ValueError("Invalid budget")
    if protect is not None and (protect.size != SIZE or protect.mode != "L"):
        raise ValueError("Protection must be a greyscale layer")
    a = rgb(image)
    initial = optical(image, m)
    log = dict(
        before=initial,
        after=initial,
        decision="review",
        reason=None,
        attempts=[],
        changed=0,
        outside=0,
        scope="camera-edge evidence only",
    )

    def stop(reason):
        log["reason"] = reason
        return image.copy(), Image.new("L", SIZE), log

    if initial["pass_edges"]:
        log["decision"] = "keep"
        return stop("edge-support")
    if not max_passes:
        return stop("no-budget")
    bad = set(initial["bad"])
    if "silhouette" in bad or len(bad) > 2:
        return stop("global-disagreement")
    ids = m["id"]
    match = projection(m)
    part = np.zeros(SIZE, bool)
    if "spoon" in bad:
        part |= (ids == SHAFT) | (ids == BOWL)
    if "handle" in bad:
        part |= ids == LOOP
    if "rim" in bad:
        part |= ids == RIM
    if "liquid" in bad:
        part |= ids == TEA
    if "buried" in bad:
        part |= (m["spoon_z"] < INF / 2) & (ids != SHAFT) & (ids != BOWL)
    if not part.any():
        return stop("no-local-evidence")
    surface = structural_texture(image, flat, m)
    for i in range(max_passes):
        # Extend by at most eight pixels to recover an edge occluded by the donor.
        stamp = grow(part, 1 if i == 0 else 5)
        if i == 1:
            for key in bad:
                stamp |= grow(match[key], 6)
        allowed = grow(stamp, 3)
        if allowed.mean() > 0.085:
            return stop("mask-too-large")
        if protect is not None and np.any(allowed & (np.asarray(protect) > 0)):
            return stop("protected")
        alpha = cv.GaussianBlur(np.uint8(stamp) * 255, (7, 7), 0.88)
        candidate = blend(a, surface, alpha)
        diff = np.any(a != candidate, axis=2)
        if (diff & ~allowed).any():
            raise ValueError("Protected region changed")
        result = Image.fromarray(candidate)
        post = optical(result, m)
        log["attempts"].append(
            dict(index=i + 1, verification=post, mask_pixels=int(allowed.sum()))
        )
        if post["pass_edges"] and diff.any():
            log.update(
                decision="corrected",
                reason="edge-recheck",
                after=post,
                changed=int(diff.sum()),
            )
            return result, mask_image(allowed), log
    return stop("verification-failed")


def reversible(path, base, mask, out):
    if mask.getbbox():
        stack, _, cost = protected_edit(base, out, mask)
        if cost["outside_final"]["changed"]:
            raise ValueError("Drift")
    else:
        if base.tobytes() != out.tobytes():
            raise ValueError("Unexpected edit")
        stack = [Layer("原始底图", base.convert("RGBA"))]
    write_ora(path, base.size, stack)
    size, back = read_ora(path)
    if render(size, back).convert("RGB").tobytes() != out.tobytes():
        raise ValueError("Patch mismatch")


def export_cup(folder, base, guide, code, protect=None):
    s, m, flat = target_data(guide, code)
    folder = Path(folder)
    folder.mkdir(exist_ok=False)
    out, mask, rec = fix(base, m, flat, protect)
    rec["design"] = s.json()
    rec["limits"] = dict(edge=MIN_EDGE, bad_ghost=MAX_GHOST, pixels=RADIUS)
    if rec["decision"] == "corrected":
        following, _, audit = fix(out, m, flat, protect)
        if audit["decision"] != "keep" or following.tobytes() != out.tobytes():
            raise ValueError("Not stable")
        rec["idempotent"] = True
    base.save(folder / "original.png")
    out.save(folder / "result.png")
    mask.save(folder / "area.png")
    heatmap(base, out).save(folder / "difference.png")
    reversible(folder / "project.ora", base, mask, out)
    rec.update(
        original_hash=digest(folder / "original.png"),
        result_hash=digest(folder / "result.png"),
    )
    save(folder / "check.json", rec)
    return rec


def combine(folder, plate, donor, guide, code):
    """Separate composition experiment, never counted as a corrected model sample."""
    folder = Path(folder)
    folder.mkdir(exist_ok=False)
    s, m, flat = target_data(guide, code)
    material = structural_texture(donor, flat, m)
    body = m["id"] > DESK
    n = 1024
    cast = np.asarray(cast_shadow(s, n))
    contact = np.uint8(
        np.clip(cv.GaussianBlur(body.astype("float32"), (0, 0), 7) * 195, 0, 125)
    )
    contact[:650] = 0
    shade = np.maximum(np.uint8(cast.astype(float) * 0.43), contact)
    shadow = Image.new("RGBA", SIZE, (100, 67, 49, 0))
    shadow.putalpha(Image.fromarray(shade))
    stack = material_layers(Image.fromarray(material), m)[:-2]
    stack += [
        Layer("投影与接触", shadow),
        Layer("空桌 · 生成底图", plate.convert("RGBA")),
    ]
    target = folder / "project.ora"
    merged = write_ora(target, SIZE, stack).convert("RGB")
    size, back = read_ora(target)
    if render(size, back).convert("RGB").tobytes() != merged.tobytes():
        raise ValueError("Composite drift")
    allowed = body | (shade > 0)
    if np.any((rgb(merged) != rgb(plate))[~allowed]):
        raise ValueError("Composite escaped")
    merged.save(folder / "candidate.png")
    mask_image(allowed).save(folder / "area.png")
    ratio = int(np.any(material[body] != rgb(flat)[body], axis=1).sum())
    liquid = m["id"] == TEA
    if np.any(rgb(merged)[liquid] != rgb(flat)[liquid]):
        raise ValueError("Opaque surface drift")
    out = dict(
        kind="separate layered candidate, not a repaired raw image",
        pose=code,
        template_pixels=int(body.sum()),
        texture_pixels=ratio,
        locked_liquid_pixels=int(liquid.sum()),
        changed_liquid_pixels=0,
        protected_change=0,
        edge=optical(merged, m),
        layers=[layer.name for layer in stack],
    )
    save(folder / "composition.json", out)
    return out


def injected(guide):
    cases = []
    previews = []
    for code in ("H", "L"):
        s, m, flat = target_data(guide, code)
        ids = m["id"]
        for typ in (
            "good",
            "no-handle",
            "missing-shaft",
            "see-through",
            "wrong-side",
            "blank",
            "protected",
            "no-budget",
        ):
            im = flat.copy()
            guard = None
            budget = 2
            if typ == "no-handle":
                im.paste((236, 211, 177), mask=mask_image(grow(ids == LOOP, 4)))
            if typ in ("missing-shaft", "protected", "no-budget"):
                im.paste((232, 233, 222), mask=mask_image(grow(ids == SHAFT, 5)))
                if typ == "protected":
                    guard = mask_image(ids == SHAFT)
                if typ == "no-budget":
                    budget = 0
            if typ == "see-through":
                im.paste(
                    (84, 95, 112),
                    mask=mask_image((m["spoon_z"] < INF / 2) & (ids != SHAFT)),
                )
            if typ == "wrong-side":
                im = im.transpose(Image.Transpose.FLIP_LEFT_RIGHT)
            if typ == "blank":
                im = Image.new("RGB", SIZE, "#ebe4d9")
            out, a, r = fix(im, m, flat, guard, budget)
            goal = (
                "keep"
                if typ == "good"
                else (
                    "corrected"
                    if typ in ("missing-shaft", "no-handle", "see-through")
                    else "review"
                )
            )
            changed = rgb(im) != rgb(out)
            outside = int(np.any(changed, axis=2)[np.asarray(a) == 0].sum())
            stable = True
            if r["decision"] == "corrected":
                check, _, another = fix(out, m, flat)
                stable = (
                    another["decision"] == "keep" and check.tobytes() == out.tobytes()
                )
            rec = dict(
                key=code + "_" + typ,
                expected=goal,
                decision=r["decision"],
                reason=r["reason"],
                before=r["before"],
                after=r["after"],
                changed=r["changed"],
                outside=outside,
                idempotent=stable,
                passed=bool(r["decision"] == goal and not outside and stable),
            )
            cases.append(rec)
            if typ in ("missing-shaft", "see-through", "no-handle") and code == "H":
                previews.append((rec["key"], im, out, a))
    return cases, previews
