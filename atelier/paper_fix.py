"""A bounded, reversible bookmark repair. The detector only gets the side of the canvas."""

from pathlib import Path
import numpy as np
from PIL import Image
import cv2 as cv
from .geometry import projected, audit
from .sight import rgb, observe, strip
from .common import save, digest
from .canvas import heatmap, Layer, protected_edit, write_ora, read_ora, render

SIZE = (1024, 1024)
LIMITS = dict(corner=6.0, hole=4.0, radius=2.5)


def paper_reference(s):
    if not audit(s)["ok"] or tuple(s["canvas"]) != SIZE:
        raise ValueError("Not an accepted sheet geometry")
    pp = projected(s)
    q, h = np.array(pp["bookmark"]), np.array(pp["hole"])
    c = h.mean(axis=0)
    return dict(
        side=s["side"],
        corners=q.tolist(),
        hole=c.tolist(),
        ring=h.tolist(),
        book=pp["book"],
        radius=float(np.mean(np.linalg.norm(h - c, axis=1))),
    )


def compare_paper(seen, target):
    out = {"status": seen["status"], "pass": False}
    if "corners" not in seen:
        return out
    a = np.asarray(seen["corners"])
    b = np.asarray(target["corners"])
    dist = np.linalg.norm(a - b, axis=1)

    def delta(p):
        return round(float((p[2:, 0].sum() - p[:2, 0].sum()) * 0.5), 2)

    out.update(
        corner=round(float(max(dist)), 2),
        corner_mean=round(float(dist.mean()), 2),
        drift=round(float(np.linalg.norm(a.mean(axis=0) - b.mean(axis=0))), 2),
        dx=delta(a),
        goal_dx=delta(b),
    )
    if seen["status"] == "ok":
        h = seen["holes"][0]
        out.update(
            hole=round(float(np.linalg.norm(np.array(h["xy"]) - target["hole"])), 2),
            radius=round(float(abs(h["radius"] - target["radius"])), 2),
        )
        out["pass"] = all(out[k] <= v for k, v in LIMITS.items())
    return out


def polygon(points, aa=False):
    a = np.zeros(SIZE, np.uint8)
    cv.fillPoly(
        a,
        [np.rint(np.array(points) * 16).astype(np.int32)],
        255,
        lineType=cv.LINE_AA if aa else cv.LINE_8,
        shift=4,
    )
    return a


def dilate(a, r):
    return cv.dilate(
        a, cv.getStructuringElement(cv.MORPH_ELLIPSE, (2 * r + 1, 2 * r + 1))
    )


def reconstruct_wood(src, area):
    """Recover illumination smoothly, taking grain from a continuous strip of clear desk.

    The source image does not tell us what used to be underneath the bookmark.
    This is a local estimate; changes are still clipped by the caller's edit mask.
    """
    rows, cols = np.where(area)
    if not len(rows):
        return src.copy()
    x0, x1 = int(cols.min()), int(cols.max()) + 1
    y0, y1 = int(rows.min()), int(rows.max()) + 1
    if x0 < 12 or x1 > 1012 or y0 < 6 or y1 > 1018:
        raise ValueError("Insufficient border samples")
    # A coarse harmonic interpolation avoids copying vertical shadows into every row.
    sw, sh = x1 - x0 + 24, y1 - y0 + 12
    block = src[y0 - 6 : y1 + 6, x0 - 12 : x1 + 12]
    missing = dilate(area[y0 - 6 : y1 + 6, x0 - 12 : x1 + 12], 4)
    dims = (max(10, sw // 3), max(10, sh // 3))
    scar = cv.resize(missing, dims, interpolation=cv.INTER_AREA) > 8
    coarse = cv.resize(block, dims, interpolation=cv.INTER_AREA).astype(np.float32)
    fill = coarse.copy()
    fill[scar] = coarse[~scar].mean(axis=0)
    for _ in range(75):
        mix = cv.blur(fill, (5, 5))
        fill[scar] = mix[scar]
    soft = cv.resize(fill, (sw, sh), interpolation=cv.INTER_CUBIC)
    # The outward lane is on the far side of the book. Transfer only the
    # high-frequency residual, bounded so a new edge cannot dominate the wood.
    outward = x0 + x1 >= src.shape[1]
    a, b = (x1 + 15, src.shape[1] - 3) if outward else (3, x0 - 15)
    estimate = soft[rows - y0 + 6, cols - x0 + 12]
    if b - a >= 32:
        wood = src[y0 - 4 : y1 + 4, a:b].astype(np.float32)
        grain = wood - cv.GaussianBlur(wood, (0, 0), 3.2)
        span = x1 - x0
        if grain.shape[1] < span:
            grain = cv.resize(
                grain, (span, grain.shape[0]), interpolation=cv.INTER_LINEAR
            )
        if not outward:
            grain = grain[:, -span:]
        sample = np.clip(grain[rows - y0 + 4, cols - x0], -16, 16)
        estimate += sample
    out = src.copy()
    out[rows, cols] = np.uint8(np.clip(estimate + 0.5, 0, 255))
    return out


def constrain(q, target, protect):
    goal = target["corners"]
    initial = polygon(q)
    dest = polygon(goal)
    if np.linalg.norm(np.asarray(q) - goal, axis=1).max() > 104:
        return None, "large-move"
    allowed = dilate(cv.bitwise_or(initial, dest), 11)
    xs, ys = np.where(allowed)[1], np.where(allowed)[0]
    x0, x1 = strip(target["side"])
    if (
        xs.min() < max(13, x0)
        or xs.max() >= min(1011, x1)
        or ys.min() < 12
        or ys.max() > 1011
    ):
        return None, "edge-or-lane"
    if np.any(allowed & dilate(polygon(target["book"]), 9)):
        return None, "book-protected"
    if protect is not None:
        if protect.mode != "L" or protect.size != SIZE:
            raise ValueError("Need a grey protection layer")
        if np.any((allowed > 0) & (np.asarray(protect) > 0)):
            return None, "user-protected"
    if np.count_nonzero(allowed) > 0.095 * 1024**2:
        return None, "mask-too-large"
    return allowed, None


def blend(base, ink, alpha):
    a = alpha.astype(np.float32)[:, :, None] / 255
    return np.uint8(
        np.clip(base * (1 - a) + np.array(ink, dtype="float32") * a + 0.5, 0, 255)
    )


def propose(src, obs, target, allowed, strong):
    q = np.float32(obs["corners"])
    v = np.float32(target["corners"])
    h = obs["holes"][0]
    # Inpaint the OLD hole in the source texture, then rectify the paper to the requested design.
    hole_mask = np.zeros(SIZE, np.uint8)
    cv.circle(
        hole_mask,
        tuple(np.rint(h["xy"]).astype(int)),
        int(np.ceil(h["radius"] * 1.36)) + 4,
        255,
        -1,
    )
    clean = cv.inpaint(src, hole_mask, 4, cv.INPAINT_TELEA)
    centre = q.mean(axis=0)
    shrink = centre + (q - centre) * np.float32([0.90, 0.973])
    H = cv.getPerspectiveTransform(shrink.astype(np.float32), v)
    texture = cv.warpPerspective(clean, H, SIZE, flags=cv.INTER_CUBIC)
    mask = polygon(v, True)
    ring = polygon(target["ring"], True)
    alpha = cv.subtract(mask, ring)
    # Clean away the old contact shadow. Protected pixels are restored explicitly below.
    old = dilate(polygon(q), 7)
    bg = reconstruct_wood(src, old)
    wood = blend(src, bg, cv.GaussianBlur(old, (9, 9), 1.25))
    cast = cv.warpAffine(alpha, np.float32([[1, 0, 1.8], [0, 1, 2.7]]), SIZE)
    shadow = cv.GaussianBlur(cast, (13, 13), 1.85)
    wood = blend(wood, [92, 59, 38], np.uint8(shadow * 0.24))
    done = blend(wood, texture, alpha)
    edge = np.zeros(SIZE, np.uint8)
    for path in (v, target["ring"]):
        seq = np.rint(np.array(path) * 16).astype("int32")
        cv.polylines(
            edge, [seq], True, 247 if strong else 194, 2 if strong else 1, cv.LINE_AA, 4
        )
    inside = cv.subtract(dilate(ring, 1), ring)
    edge = cv.max(edge, np.uint8(inside * 0.45))
    done = blend(done, [91, 75, 65] if strong else [117, 93, 76], edge)
    done[allowed == 0] = src[allowed == 0]
    return Image.fromarray(done)


def punch_mask(observed, target, guard):
    # Two small neighbourhoods, constrained to the existing paper.
    h = observed["holes"][0]
    remove = np.zeros(SIZE, np.uint8)
    cv.circle(
        remove,
        tuple(np.rint(h["xy"]).astype(int)),
        int(np.ceil(h["radius"] * 1.25)) + 4,
        255,
        -1,
    )
    inscribed = cv.erode(polygon(observed["corners"]), np.ones((5, 5), np.uint8))
    area = cv.bitwise_or(remove, dilate(polygon(target["ring"]), 3))
    if np.any((area > 0) & ((inscribed == 0) | (guard == 0))):
        return None
    return area, remove


def repunch(src, before, target, local, strong):
    permitted, remove = local
    cleaned = cv.inpaint(src, remove, 3, cv.INPAINT_TELEA)
    ring = polygon(target["ring"], True)
    wood = reconstruct_wood(src, dilate(polygon(before["corners"]), 7))
    offset = cv.warpAffine(ring, np.float32([[1, 0, 1.3], [0, 1, 2]]), SIZE)
    light = cv.GaussianBlur(offset, (5, 5), 1)
    wood = blend(wood, [82, 53, 29], np.uint8((255 - light) * 0.41))
    done = blend(cleaned, wood, ring)
    stroke = np.zeros(SIZE, np.uint8)
    cv.polylines(
        stroke,
        [np.rint(np.array(target["ring"]) * 16).astype("int32")],
        True,
        230 if strong else 193,
        2 if strong else 1,
        cv.LINE_AA,
        4,
    )
    done = blend(done, [102, 69, 48], stroke)
    done[permitted == 0] = src[permitted == 0]
    return Image.fromarray(done)


def solve(base, scene, protect=None, attempts=2):
    if type(attempts) is not int or not 0 <= attempts <= 2:
        raise ValueError("At most two passes")
    target = paper_reference(scene)
    before = observe(base, scene["side"])
    report = dict(
        target=target,
        limits=LIMITS,
        before=before,
        first=compare_paper(before, target),
        attempts=[],
        decision="review",
        reason=None,
        outside=0,
        changed=0,
        mechanism="paper reprojection and local surface recovery",
    )
    report["after"] = before
    report["last"] = report["first"]

    def hold(reason):
        report["reason"] = reason
        return base.copy(), Image.new("L", SIZE), report

    if report["first"]["pass"]:
        report["decision"] = "keep"
        return hold("already-aligned")
    if before["status"] != "ok" or before.get("quality", 0) < 0.79:
        return hold("measurement-" + before["status"])
    if attempts == 0:
        return hold("no-budget")
    a = rgb(base)
    permitted, reason = constrain(before["corners"], target, None)
    if reason:
        return hold(reason)
    small = (
        punch_mask(before, target, permitted)
        if report["first"]["corner"] <= LIMITS["corner"]
        else None
    )
    if small:
        permitted = small[0]
        report["mechanism"] = "hole-only"
    if protect is not None:
        if protect.mode != "L" or protect.size != SIZE:
            raise ValueError("Need a grey protection layer")
        if np.any((permitted > 0) & (np.asarray(protect) > 0)):
            return hold("user-protected")
    for i in range(attempts):
        candidate = (
            repunch(a, before, target, small, i == 1)
            if small
            else propose(a, before, target, permitted, i == 1)
        )
        obs = observe(candidate, target["side"])
        result = compare_paper(obs, target)
        diff = np.any(a != rgb(candidate), axis=2)
        outside = int((diff & (permitted == 0)).sum())
        if outside:
            raise ValueError("Protected pixels changed")
        report["attempts"].append(
            dict(pass_no=i + 1, measured=obs, result=result, outside=outside)
        )
        if result["pass"] and diff.any():
            report.update(
                after=obs,
                last=result,
                changed=int(diff.sum()),
                decision="corrected",
                reason="optical-recheck",
                mask_pixels=int((permitted > 0).sum()),
                inference="Surface previously behind paper is estimated from adjacent table pixels.",
            )
            return candidate, Image.fromarray(permitted), report
    return hold("verification-failed")


def export_repair(folder, base, scene, protect=None):
    folder = Path(folder)
    folder.mkdir(exist_ok=False)
    base = base.convert("RGB")
    image, mask, r = solve(base, scene, protect)
    base.save(folder / "original.png")
    image.save(folder / "result.png")
    mask.save(folder / "area.png")
    heatmap(base, image).save(folder / "difference.png")
    if r["decision"] == "corrected":
        layers, merged, counts = protected_edit(base, image, mask)
        if merged.convert("RGB").tobytes() != image.tobytes():
            raise ValueError("Patch did not replay")
        r["protection"] = counts
        follow, _, second = solve(image, scene, protect)
        if second["decision"] != "keep" or follow.tobytes() != image.tobytes():
            raise ValueError("Second correction")
        r["idempotent"] = True
    else:
        layers = [Layer("原始底图", base.convert("RGBA"))]
        if base.tobytes() != image.tobytes():
            raise ValueError("Unexpected change")
    stack = [Layer("校验 · 允许修改区", mask.convert("RGBA"), visible=False), *layers]
    target = folder / "project.ora"
    write_ora(target, SIZE, stack)
    size, back = read_ora(target)
    if render(size, back).convert("RGB").tobytes() != image.tobytes():
        raise ValueError("Layer drift")
    r.update(
        original_hash=digest(folder / "original.png"),
        result_hash=digest(folder / "result.png"),
    )
    save(folder / "check.json", r)
    return r
