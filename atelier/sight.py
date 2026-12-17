"""Conservative optical measurements for isolated stationery. No rating files or target coordinates."""

from itertools import combinations
import numpy as np
import cv2 as cv
from PIL import Image

cv.setNumThreads(1)
cv.ocl.setUseOpenCL(False)


def rgb(image):
    if not isinstance(image, Image.Image) or image.size != (1024, 1024):
        raise ValueError("Expected a 1024 x 1024 picture")
    return np.ascontiguousarray(np.asarray(image.convert("RGB")))


def gradients(img):
    # Retain a boundary even where grey paper and amber wood have equal luminance.
    smooth = cv.GaussianBlur(img, (5, 5), 0.85)
    x = cv.Sobel(smooth, cv.CV_32F, 1, 0)
    y = cv.Sobel(smooth, cv.CV_32F, 0, 1)
    return np.sqrt(np.max(x * x + y * y, axis=2))


def strip(side):
    if side not in ("right", "left"):
        raise ValueError("Need a declared side")
    return (676, 1024) if side == "right" else (0, 348)


def order(c):
    p = c.reshape(4, 2)
    a, b = np.split(p[np.argsort(p[:, 1])], 2)
    return np.float32(np.r_[a[np.argsort(a[:, 0])], b[np.argsort(-b[:, 0])]])


def shape(q):
    widths = np.linalg.norm(q[[1, 2]] - q[[0, 3]], axis=1)
    lengths = np.linalg.norm(q[[3, 2]] - q[[0, 1]], axis=1)
    if (
        widths.min() < 38
        or widths.max() > 176
        or lengths.min() < 194
        or lengths.max() > 438
        or widths.max() / widths.min() > 1.50
        or lengths.max() / lengths.min() > 1.27
        or not 1.9 < lengths.mean() / widths.mean() < 6.45
    ):
        return False
    if abs(q[2, 0] - q[1, 0]) > 150 or abs(q[3, 0] - q[0, 0]) > 150:
        return False
    if abs(q[1, 1] - q[0, 1]) > 52 or abs(q[2, 1] - q[3, 1]) > 52:
        return False
    return cv.isContourConvex(q)


def scan(q, g, margin=7):
    """Subpixel lines from independent cross-edge profiles, with robust fitting."""
    lines = []
    ratios = []
    strength = []
    for a, b in zip(q, np.roll(q, -1, axis=0)):
        v = b - a
        v = v / np.linalg.norm(v)
        normal = np.array([-v[1], v[0]])
        offsets = np.arange(-margin, margin + 1, dtype=np.float32)
        at = np.linspace(0.065, 0.935, 72, dtype=np.float32)[:, None]
        centre = a + (b - a) * at
        pts = centre[:, None, :] + normal * offsets[None, :, None]
        val = cv.remap(g, pts, None, cv.INTER_LINEAR, borderMode=cv.BORDER_CONSTANT)
        i = np.argmax(val / (1 + abs(offsets) * 0.125), axis=1)
        m = val[np.arange(len(i)), i]
        good = m >= 11
        ratios.append(float(good.mean()))
        strength.append(float(np.median(m)))
        if good.sum() < 24:
            return None
        pts = pts[np.arange(len(i)), i][good]
        vx, vy, cx, cy = cv.fitLine(pts, cv.DIST_HUBER, 0, 0.01, 0.01).reshape(-1)
        n = np.float32([-vy, vx])
        if abs(n @ normal) < 0.975:
            return None
        lines.append([n[0], n[1], -cx * n[0] - cy * n[1]])
    crosses = np.cross(np.roll(lines, 1, axis=0), np.asarray(lines))
    if abs(crosses[:, 2]).min() < 0.2:
        return None
    refined = np.float32(crosses[:, :2] / crosses[:, 2:])
    if not shape(refined) or np.linalg.norm(q - refined, axis=1).max() > 15:
        return None
    return refined, ratios, strength


def local_edges(crop):
    g = gradients(crop)
    # A contour in either a colour channel or the chroma difference can propose a candidate.
    r, g0, b = cv.split(crop)
    warm = cv.subtract(r, b)
    gray = cv.cvtColor(crop, cv.COLOR_RGB2GRAY)
    planes = [warm, gray, b, r]
    for a in planes:
        sm = cv.GaussianBlur(a, (5, 5), 0.95)
        for high in (18, 48):
            e = cv.Canny(sm, high * 0.38, high, L2gradient=True)
            yield cv.morphologyEx(e, cv.MORPH_CLOSE, np.ones((5, 5), np.uint8))
    for k in (9, 17, 32, 60):
        a = np.uint8(g >= k) * 255
        yield cv.morphologyEx(a, cv.MORPH_CLOSE, np.ones((5, 5), np.uint8))
    for k in [10, 17, 24, 36, 50]:
        yield cv.morphologyEx(
            np.uint8(warm < k) * 255, cv.MORPH_OPEN, np.ones((4, 4), np.uint8)
        )


def quads(crop):
    seen = set()
    for binary in local_edges(crop):
        contours, _ = cv.findContours(binary, cv.RETR_LIST, cv.CHAIN_APPROX_SIMPLE)
        for c in contours:
            if not 8900 < cv.contourArea(c) < 73000:
                continue
            perimeter = cv.arcLength(c, True)
            if perimeter < 460 or perimeter > 1450:
                continue
            for eps in (0.009, 0.022, 0.035):
                p = cv.approxPolyDP(c, eps * perimeter, True)
                if len(p) != 4:
                    continue
                q = order(p)
                if not shape(q):
                    break
                key = tuple(np.rint(q.ravel() / 3).astype(int))
                if key not in seen:
                    seen.add(key)
                    yield q
                break


def lines_candidate(crop):
    """Fallback when a highlight or wood grain opens the outer contour."""
    gray = cv.cvtColor(crop, cv.COLOR_RGB2GRAY)
    raw = cv.createLineSegmentDetector(cv.LSD_REFINE_STD).detect(gray)[0]
    if raw is None:
        return
    runs = []
    for x1, y1, x2, y2 in raw.reshape(-1, 4):
        if y1 > y2:
            x1, x2, y1, y2 = x2, x1, y2, y1
        if y2 - y1 > 190 and abs(x2 - x1) < (y2 - y1) * 0.42:
            runs.append(np.float32([[x1, y1], [x2, y2]]))
    if len(runs) > 36:
        return
    for a, b in combinations(runs, 2):
        q = order(np.r_[a, b])
        if shape(q):
            yield q


def probe_holes(img, q):
    # Rectification uses only observed corners. Map measured locations back to image pixels.
    w, h = 120, 420
    end = np.float32([[0, 0], [w - 1, 0], [w - 1, h - 1], [0, h - 1]])
    warp = cv.getPerspectiveTransform(q, end)
    inverse = cv.getPerspectiveTransform(end, q)
    rect = cv.warpPerspective(img, warp, (w, h))
    gx = gradients(rect)
    thresh = [cv.Canny(cv.GaussianBlur(rect, (5, 5), 1.0), 8, 22, L2gradient=True)]
    thresh.extend([np.uint8(gx > k) * 255 for k in (15, 28, 45)])
    circles = []
    for binary in thresh:
        binary = cv.morphologyEx(binary, cv.MORPH_CLOSE, np.ones((3, 3), np.uint8))
        binary[:4] = binary[-4:] = 0
        binary[:, :4] = binary[:, -4:] = 0
        for c in cv.findContours(binary, cv.RETR_LIST, cv.CHAIN_APPROX_NONE)[0]:
            if len(c) < 9:
                continue
            area = cv.contourArea(c)
            perimeter = cv.arcLength(c, True)
            if not (
                38 <= area <= 1900
                and perimeter > 1
                and 12.566 * area / perimeter**2 > 0.49
            ):
                continue
            (x, y), (a, b), _ = cv.fitEllipse(c)
            if not (
                6 < a <= 49
                and 6 < b <= 53
                and 0.48 < a / b < 2.15
                and 9 < x < w - 9
                and 9 < y < h - 9
            ):
                continue
            if not 0.55 < area / (0.785 * a * b) < 1.45:
                continue
            if x - min(a, b) / 2 < 2 or x + min(a, b) / 2 > w - 2:
                continue
            point = cv.perspectiveTransform(
                np.float32([[[x, y], [x + a / 2, y], [x, y + b / 2]]]), inverse
            )[0]
            scale = np.linalg.norm(point[1:] - point[0], axis=1)
            circles.append((point[0], scale.mean(), y / h))
    groups = []
    for c in circles:
        for group in groups:
            if np.linalg.norm(c[0] - group[0][0]) < max(5, group[0][1] * 0.85):
                group.append(c)
                break
        else:
            groups.append([c])
    result = []
    # Distinguish a coherent ring from clusters of paper-grain edges.
    scoremap = gradients(img)
    for seq in groups:
        if len(seq) < 2:
            continue
        centre = np.median(np.array([a[0] for a in seq]), axis=0)
        radius = float(np.median([a[1] for a in seq]))
        theta = np.linspace(0, 2 * np.pi, 48, endpoint=False)
        dr = radius * np.linspace(0.60, 1.46, 11)[:, None]
        ys = np.clip(np.rint(centre[1] + np.sin(theta) * dr).astype(int), 0, 1023)
        xs = np.clip(np.rint(centre[0] + np.cos(theta) * dr).astype(int), 0, 1023)
        ring = np.max(scoremap[ys, xs], axis=0)
        if np.median(ring) < 55 or np.percentile(ring, 20) < 24:
            continue
        # A drawn dark rim has two edges. Measure the trough between them
        # directly, instead of using the wider outline of a thresholded blob.
        rr = np.arange(max(2.0, radius * 0.45), radius * 1.65 + 0.1, 0.25)
        xm = np.float32(centre[0] + rr[:, None] * np.cos(theta))
        ym = np.float32(centre[1] + rr[:, None] * np.sin(theta))
        profile = np.median(cv.remap(img, xm, ym, cv.INTER_LINEAR).mean(axis=2), axis=1)
        index = int(profile.argmin())
        if (
            3 <= index < len(rr) - 3
            and min(profile[0], profile[-1]) - profile[index] >= 10
        ):
            radius = float(rr[index])
        result.append(
            dict(
                ring=round(float(np.median(ring)), 2),
                xy=centre.round(2).tolist(),
                radius=round(radius, 2),
                rel_y=round(float(np.median([a[2] for a in seq])), 3),
                votes=len(seq),
            )
        )

    # The highlight on the far side of a punched hole may look like a smaller
    # closed crescent. Collapse only nested detections, never disjoint punches.
    def nested(big, small):
        a, b = np.array(big["xy"]), np.array(small["xy"])
        d = np.linalg.norm(a - b)
        if d + small["radius"] <= big["radius"] + 1.2:
            return True
        if d >= big["radius"]:
            return False
        # A highlight and its dark crescent can be offset within one aperture.
        # Require at least two independently extracted encompassing contours.
        common = [
            r
            for c, r, _ in circles
            if big["radius"] < r <= big["radius"] * 1.8
            and np.linalg.norm(c - a) + big["radius"] <= r + 1.2
            and np.linalg.norm(c - b) + small["radius"] <= r + 1.2
        ]
        return len(common) >= 2

    kept = []
    for item in sorted(result, key=lambda q: -q["radius"]):
        if not any(nested(big, item) for big in kept):
            kept.append(item)
    return sorted(kept, key=lambda q: -q["votes"])


def observe(image, side):
    a = rgb(image)
    left, right = strip(side)
    crop = a[:, left:right]
    g = gradients(crop)
    picks = []
    for q in [*quads(crop), *lines_candidate(crop)]:
        fit = scan(q, g)
        if fit is None:
            continue
        loc, covers, strength = fit
        if min(covers) < 0.48 or np.mean(covers) < 0.77:
            continue
        if (
            loc[:, 0].min() < 7
            or loc[:, 0].max() >= crop.shape[1] - 7
            or loc[:, 1].min() < 9
            or loc[:, 1].max() >= 1015
        ):
            continue
        confidence = float(
            np.mean(covers) * 0.66
            + min(covers) * 0.17
            + np.mean(np.minimum(1, np.array(strength) / 65)) * 0.17
        )
        centre = loc.mean(axis=0)
        # A long trapezoid of golden sunlight can have four excellent lines.
        # For this pale paper only, check interior colour, not the expected position.
        inset = centre + (loc - centre) * 0.56
        fill = cv.fillConvexPoly(
            np.zeros(crop.shape[:2], np.uint8), np.rint(inset).astype("int32"), 255
        )
        samples = crop[fill > 0][::12].astype(np.float32)
        peak = np.maximum(1, samples.max(axis=1))
        if np.median((peak - samples.min(axis=1)) / peak) > 0.205:
            continue
        if any(
            np.linalg.norm(v[1].mean(axis=0) - centre) < 24 and v[0] >= confidence
            for v in picks
        ):
            continue
        picks.append((confidence, loc, covers))
    if not picks:
        return dict(status="no-contour")
    val, q, coverage = max(picks, key=lambda p: p[0])
    if any(
        np.linalg.norm(v[1].mean(axis=0) - q.mean(axis=0)) > 45 and v[0] > 0.84
        for v in picks
    ):
        return dict(status="ambiguous-contour")
    q = q + [left, 0]
    q = q.astype(np.float32)
    holes = probe_holes(a, q)
    status = (
        "ok"
        if len(holes) == 1 and holes[0]["rel_y"] < 0.24
        else ("no-hole" if not holes else "ambiguous-hole")
    )
    return dict(
        status=status,
        quality=round(val, 4),
        coverage=np.round(coverage, 3).tolist(),
        corners=np.round(q, 2).tolist(),
        center=((q.max(axis=0) + q.min(axis=0)) * 0.5).round(2).tolist(),
        holes=holes,
    )


def book_outline(im):
    """Estimate the outer support of a pale page pair. Do not use requested y coordinates."""
    paper = im[:, :710]
    r, g, b = cv.split(paper)
    warm = cv.subtract(r, b)
    gray = cv.cvtColor(paper, cv.COLOR_RGB2GRAY)
    contour = gradients(paper)
    envelope = cv.dilate(contour, np.ones((7, 7), np.uint8))
    candidates = []
    for delta in (14, 23, 32, 40, 55):
        raw = np.uint8((warm <= delta) & (gray > 144)) * 255
        cm = cv.morphologyEx(raw, cv.MORPH_CLOSE, np.ones((15, 15), np.uint8))
        for c in cv.findContours(cm, cv.RETR_EXTERNAL, cv.CHAIN_APPROX_SIMPLE)[0]:
            x, y, w, h = cv.boundingRect(c)
            if (
                x < 12
                or y < 8
                or x + w >= 709
                or y + h > 1014
                or not 406 < w < 651
                or not 293 < h < 556
            ):
                continue
            area = cv.contourArea(c)
            if area < 0.57 * w * h:
                continue
            box = cv.minAreaRect(c)
            if area < 0.8 * np.prod(box[1]):
                continue
            points = cv.convexHull(c)
            shape = cv.approxPolyDP(points, cv.arcLength(points, True) * 0.026, True)
            if len(shape) != 4:
                continue
            edge = np.zeros_like(cm)
            cv.drawContours(edge, [shape], 0, 255, 1)
            values = envelope[edge > 0]
            score = float((values > 17).mean())
            if score > 0.58:
                candidates.append(
                    (
                        score,
                        area,
                        [float(x), float(y), float(x + w - 1), float(y + h - 1)],
                    )
                )
    return max(candidates)[2] if candidates else None


def book_bounds(image, side):
    """Require a connected spread. No target y or expected book centre."""
    im = rgb(image)
    if side == "left":
        im = np.ascontiguousarray(im[:, ::-1])
    observed = book_outline(im)
    if observed:
        if side == "right":
            return observed
        return [1023 - observed[2], observed[1], 1023 - observed[0], observed[3]]
    # Do not substitute four unrelated maxima: the window can have a
    # stronger top edge than the book. Record a missing measurement.
    return None
