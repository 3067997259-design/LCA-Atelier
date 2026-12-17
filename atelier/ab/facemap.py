"""Leave the camera alone. Use an eye-line coordinate system for measurements,
bounded local expressions and transfer back onto the native parent pixel grid.
"""

import cv2
import numpy as np
from PIL import Image

from .session import check, WORK
from .frontcheck import inspect
from .plates import rgb, grow, shrink, ellipse
from .flat import marks, axis, IRIS, FACE, HAIR, EAR, EYE, PIN

STEP = 218.0
ORIGIN = np.array([512.0, 496.0], np.float32)


def scale_xy():
    y, x = np.mgrid[:1024, :1024].astype(np.float32)
    return (x - ORIGIN[0]) / STEP, (y - ORIGIN[1]) / STEP


def project(points, m):
    points = np.asarray(points, np.float32)
    return points @ m[:, :2].T + m[:, 2]


def register(im, slant):
    """Slant uses the original 27 entries, never a newly annotated face."""
    tonal = False
    if slant:
        s = marks()
        c, u, v, d = axis(s)
        check(im.size == Image.open(WORK / "flat/labels.png").size, "Parent alignment")
        ref = np.array([s["R_iris"], s["L_iris"]])
        source = "archived geometry and segmentation"
    else:
        f = inspect(im)
        if not f["frame"]:
            from .graphite import propose

            f = propose(im)
            tonal = True
            check(f["body"]["usable"], "Could not validate the fallback alignment")
            check(
                len(f["detected"]) == 1 and f["detected"][0]["side"] == "right",
                "Cannot reliably protect the fastening",
            )
        ref = np.asarray([[r["x"], r["y"]] for r in f["frame"]["eyes"]], np.float32)
        c = ref.mean(axis=0)
        u = ref[1] - ref[0]
        v = np.array([-u[1], u[0]])
        d = np.linalg.norm(u)
        source = (
            "inherited B eyelid detector, low-saturation fallback"
            if tonal
            else "detected pair, single frontal parent"
        )
    a = np.vstack((u, v)) * STEP / (d * d)
    m = np.column_stack((a, ORIGIN - a @ c))
    mat = m.astype(np.float64)
    inv = cv2.invertAffineTransform(mat)
    roundtrip = np.max(np.abs(project(project(ref, mat), inv) - ref))
    check(roundtrip < 1.0e-3, "Bad coordinates")
    accessories = [] if slant else [project(pin["points"], mat).tolist() for pin in f["detected"]]
    return dict(
        to_crop=mat.tolist(),
        native=inv.tolist(),
        points=ref.tolist(),
        unit=float(d),
        slant=slant,
        detected_accessories=accessories,
        tonal=tonal,
        source=source,
        max_roundtrip=float(roundtrip),
        determinant=float(np.linalg.det(a)),
    )


def provisional(im, geo):
    mat = np.asarray(geo["to_crop"])
    return cv2.warpAffine(rgb(im), mat, (1024, 1024), flags=cv2.INTER_LANCZOS4, borderValue=(254, 252, 247))


def native(data, geo, size, nearest=False):
    return cv2.warpAffine(
        data, np.asarray(geo["native"]), size, flags=cv2.INTER_NEAREST if nearest else cv2.INTER_LINEAR
    )


def strongest_component(b, prior_x, prior_y, radius, minimum):
    n, ids, stats, centers = cv2.connectedComponentsWithStats(b.astype(np.uint8))
    choices = []
    for i in range(1, n):
        if stats[i, 4] < minimum:
            continue
        dx, dy = centers[i] - [prior_x, prior_y]
        if max(abs(dx), abs(dy)) > radius:
            continue
        score = stats[i, 4] / (1 + (dx * dx + dy * dy) / (0.45 * radius) ** 2)
        choices.append((score, i))
    if not choices:
        return np.zeros(b.shape, bool)
    return ids == max(choices)[1]


def guards(luma):
    """Long near-vertical dark structures crossing the eye-height zone. Look
    both ways to retain sloping strands in front and the far cheek edge."""
    length = round(0.245 * STEP)
    a = (luma < 174).astype(np.uint8)
    keep = np.zeros_like(a)
    for slope in np.linspace(-0.96, 0.96, 19):
        k = np.zeros((length | 1, length | 1), np.uint8)
        bx = k.shape[1] // 2
        dx = round(slope * bx)
        cv2.line(k, (bx - dx, 0), (bx + dx, bx * 2), 1, 1)
        keep |= cv2.morphologyEx(a, cv2.MORPH_OPEN, k)
    return grow(keep, 3)


def rail_fit(luma, side, cx, cy, rx, w):
    """Estimate the temple separator under an open lash using evidence ABOVE
    and BELOW, not by following the lash itself. No ground-truth closed eye."""
    # Trace short candidates on an image pyramid in normalized coordinates.
    dx = np.linspace(0.10, 0.59, 60) + rx * 0.26
    tilt = np.linspace(-0.38, 0.54, 41)
    q = np.linspace(-0.75, 0.53, 182)
    scores = []
    for slope in tilt:
        # Outward at temple level; a slight convexity towards the cheek.
        xx = cx + side * (dx[:, None] + slope * q - 0.24 * q * q)
        yy = cy + q
        u = np.rint(xx * STEP + ORIGIN[0]).astype(int)
        v = np.rint(yy * STEP + ORIGIN[1]).astype(int)
        samples = np.clip((213 - luma[v, u].astype(np.float32)) / 110, 0, 1)
        lower = samples[:, (q > 0.195) & (q < 0.512)].mean(axis=1)
        upper = samples[:, (q < -0.425) & (q > -0.74)].mean(axis=1)
        center = samples[:, (q > -0.182) & (q < 0.128)].mean(axis=1)
        score = (
            lower * 0.46
            + upper * 0.25
            + center * 0.13
            + np.sqrt(lower * upper) * 0.25
            - 0.11 * np.abs(slope)
            - 0.44 * np.abs(dx - w * 0.52)
        )
        j = int(np.argmax(score))
        scores.append((float(score[j]), float(dx[j]), float(slope)))
    score, d, s = max(scores)
    secondary = None
    if side == 1 and score > 0.22:
        # Look for an independently supported second pencil edge. Require
        # agreement on opposite sides of the occluder.
        ds, sl = np.meshgrid(np.linspace(0.066, 0.156, 29), np.linspace(-0.22, 0.04, 19))
        ds = ds.ravel()
        sl = sl.ravel()
        pred = cx + d + ds[:, None] + (s + sl[:, None]) * q - 0.24 * q * q
        u = np.rint(pred * STEP + ORIGIN[0]).astype(int)
        v = np.rint((cy + q) * STEP + ORIGIN[1]).astype(int)
        weight = np.clip((211 - luma[v, u].astype(np.float32)) / 95.0, 0.0, 1.0)
        above = weight[:, (q < -0.235) & (q > -0.505)].mean(axis=1)
        below = weight[:, (q > 0.225) & (q < 0.464)].mean(axis=1)
        scores = np.minimum(above, below) + 0.42 * np.sqrt(above * below)
        k = int(scores.argmax())
        if min(above[k], below[k]) > 0.235:
            secondary = dict(delta=float(ds[k]), slope=float(sl[k]), agreement=float(scores[k]))
    return dict(distance=d, slope=s, confidence=score, expected_width=w, secondary=secondary)


def face_parts(a, geo):
    x, y = scale_xy()
    labels = None
    if geo["slant"]:
        base = np.asarray(Image.open(WORK / "flat/labels.png"))
        labels = cv2.warpAffine(base, np.array(geo["to_crop"]), (1024, 1024), flags=cv2.INTER_NEAREST)
        skin = np.isin(labels, [FACE, EYE, IRIS, EAR])
        hair = np.isin(labels, [HAIR, PIN])
        mx, my = (project(marks()["lips"], np.array(geo["to_crop"])) - ORIGIN) / STEP
    else:
        # A neutral expression at normal portrait scale, supported by a
        # short dark stroke below the eyes. Refuse an uncertain mouth.
        q = cv2.cvtColor(a, cv2.COLOR_RGB2GRAY)
        bh = cv2.morphologyEx(q, cv2.MORPH_BLACKHAT, ellipse(4))
        face = ((x / 1.05) ** 2 + ((y + 0.14) / 1.21) ** 2) < 1
        jawzone = (abs(x) < 0.235) & (y > 0.35) & (y < 0.86) & face
        candidates = (bh > 25) & (q < 205) & jawzone
        best = strongest_component(grow(candidates, 2), ORIGIN[0], ORIGIN[1] + 0.59 * STEP, 0.21 * STEP, 43)
        check(best.any(), "Mouth insufficiently localized")
        mx, my = float(np.mean(x[best])), float(np.mean(y[best]))
        r, g, b = a.astype(np.int16).transpose(2, 0, 1)
        skin = face & (r > 172) & (g > 128) & (r - g > 1) & (r - g < 64) & (g - b < 32)
        hair = grow((g - b > 22) & (r - g < 36) & (r > 155), 2) & ~skin
    features = {}
    details = []
    color = a.astype(np.int16)
    gmask = (
        (color[:, :, 1] > color[:, :, 0] + 2) & (color[:, :, 1] >= color[:, :, 2]) & (color[:, :, 1] < 220)
    )
    if geo.get("tonal"):
        from .graphite import pigment_field

        gmask = pigment_field(a, STEP, ORIGIN)
        protection = np.zeros(x.shape, np.uint8)
        for poly in geo["detected_accessories"]:
            cv2.fillConvexPoly(protection, np.rint(poly).astype(np.int32), 1)
        protection = grow(protection, 12)
    luma = cv2.cvtColor(a, cv2.COLOR_RGB2GRAY)
    rails = guards(luma)
    for i, side in enumerate((-1, 1)):
        start = side * 0.5
        local = (np.abs(x - start) < 0.37) & (np.abs(y) < 0.37)
        pigment = strongest_component(
            shrink(grow(gmask & local, 5), 4), ORIGIN[0] + STEP * start, ORIGIN[1], 0.23 * STEP, 70
        )
        label_source = "paired grey under each lid" if geo.get("tonal") else "observed pigment"
        if labels is not None and (pigment.sum() < 690 or pigment.sum() > 11100):
            pigment = (labels == IRIS) & local
            label_source = "intake shape"
        check(pigment.sum() > 145, "No iris evidence")
        # Fit the actual pigment envelope, not an assumed round iris.
        lo, hi = np.percentile(x[pigment], [2, 98])
        bottom, top = np.percentile(y[pigment], [98, 2])
        cx = 0.5 * (lo + hi)
        cy = 0.5 * (bottom + top)
        rx = float(np.clip((hi - lo) * 0.51, 0.079, 0.265))
        ry = float(np.clip((bottom - top) * 0.55, 0.105, 0.286))
        dx = x - cx
        dy = y - cy
        if labels is not None:
            window = local & np.isin(labels, [EYE, IRIS])
            window = grow(shrink(grow(window, 3), 2), 4)
            window = strongest_component(
                window, ORIGIN[0] + STEP * cx, ORIGIN[1] + STEP * cy, 0.245 * STEP, 36
            )
        else:
            white = (color.min(axis=2) > 191) & (np.ptp(color, axis=2) < 24)
            r = (dx / (rx * 1.9)) ** 2 + (dy / (ry * 1.16)) ** 2
            window = local & (r < 1.1) & (white | (luma < 143))
            window = strongest_component(
                grow(window | pigment, 6), ORIGIN[0] + STEP * cx, ORIGIN[1] + STEP * cy, 0.265 * STEP, 60
            )
        window |= pigment
        # Upper ridge near the observed white and iris, avoiding connected fringe.
        near = grow(window, 0.082 * STEP)
        ridge = (luma < 150) & local & near & (dy < -0.055) & (dy > -ry - 0.105)
        if labels is not None:
            fringe = hair & ~grow(window, 6)
        else:
            fringe = hair & ~grow(window, 2)
        ridge &= ~fringe
        left, right = np.percentile(x[window | ridge], [1, 99])
        width = float(np.clip(right - left, 0.315, 0.72))
        center = float(np.clip(0.5 * (left + right), cx - 0.113, cx + 0.113))
        band = (np.abs(x - center) < width * 0.62) & (dy > -ry - 0.18) & (dy < ry + 0.09)
        cheek = ((dx / (0.28 + rx * 0.27)) ** 2 + ((dy - ry - 0.126) / 0.148) ** 2) < 1
        # Brow requires both darkness and a long horizontal response.
        maximum = 0.89 if labels is not None else 0.69
        minimum = max(0.375, ry + 0.161) if labels is not None else max(0.285, ry + 0.085)
        head = (luma < 171) & (dy < -minimum) & (dy > -maximum) & (np.abs(dx) < max(0.36, width * 0.60))
        grad_x = cv2.Sobel(luma, cv2.CV_32F, 1, 0)
        grad_y = cv2.Sobel(luma, cv2.CV_32F, 0, 1)
        brow = head & (np.abs(grad_y) > np.abs(grad_x) * 1.42) & ~rails
        brow = strongest_component(
            grow(brow, 4), ORIGIN[0] + STEP * cx, ORIGIN[1] - STEP * (minimum + 0.19), 0.33 * STEP, 160
        )
        rows, cols = np.where(brow)
        if cols.size and (
            (cols.max() - cols.min()) < 0.147 * STEP
            or (cols.max() - cols.min()) < 1.6 * (rows.max() - rows.min())
        ):
            brow[:] = False
        if geo.get("tonal"):
            from .graphite import trace_brow

            brow = trace_brow(luma, STEP, ORIGIN, (cx, cy), rails, protection)
        iris = grow(pigment, 2)
        aperture = grow(window | ridge, 8) & band
        # A dark iris boundary and a pointed outer lash can also be long.
        # Only pin contours *outside* the iris, on the temple side.
        beyond = side * dx
        guard = rails & ~grow(iris, 2) & (beyond > rx + 0.041) & ((dy > 0.021) | (beyond > 0.35))
        if labels is not None:
            # Lines immediately below the aperture that head toward the
            # jaw are not eyelids. Require continuity toward the lower cheek.
            below = (luma < 154) & (dy > 0.023) & (beyond > rx + 0.03) & (dy < ry + 0.23) & local
            guard |= grow(below & rails, 2) & ~grow(iris, 2)
        eye_area = (grow(iris | aperture, 7) & band) & ~(fringe & ~grow(ridge, 4)) & ~guard
        # When closing an eye, disappearing lashes must no longer be
        # protected as long lines. Keep contours beyond the outer canthus.
        envelope = (((x - center) / (width * 0.66)) ** 2 + ((dy + 0.035) / (ry + 0.192)) ** 2) < 1.0
        envelope &= (dy < ry + 0.084) & (dy > -ry - 0.163)
        eligible = (dy < ry + 0.054) & (dy > -ry - 0.133) & (beyond > -0.399)
        erase = (grow(window | ridge, 11) | iris) & envelope
        shade = (luma < 155) & eligible
        erase |= grow(shade & grow(erase, 11), 7) & envelope
        erase |= grow(iris, 7)
        # Far cheek and fringe continue downward. Favor actual ink at the
        # sides over a full rectangular redraw.
        border = rails & (beyond > rx + 0.088) & (dy > 0.017)
        if labels is not None and i == 0:
            border |= (x < center - 0.405 * width) & rails
        erase &= ~(border & ~grow(iris, 2))
        rail = rail_fit(luma, side, cx, cy, rx, width)
        uses = geo["slant"] and rail["confidence"] > 0.18
        if uses:
            outside = side * dx - rail["distance"] - rail["slope"] * dy + 0.24 * dy * dy
            margin = 0.043 if i == 0 else 0.18
            # Leave the far cheek intact. At the visible temple the sweep of
            # the upper lid obscures the strand and must be removed.
            join = (
                (np.abs(dy + 0.035) < ry + 0.04)
                & (beyond > rx - 0.036)
                & (outside < margin)
                & (dy < ry + 0.027)
            )
            erase |= join
            if i == 1:
                # Trace a dark projecting tip beyond the fringe only when
                # attached to this aperture, never jump all the way to the ear.
                extra = (outside > 0.025) & (outside < 0.178) & (np.abs(dy) < 0.18) & (luma < 124)
                erase |= grow(extra, 6) & grow(erase, 10)
            erase &= outside < margin
        features.update(
            {
                k + str(i): v
                for k, v in dict(
                    iris=iris,
                    lid=ridge,
                    window=window,
                    brow=brow,
                    cheek=cheek & skin & ~grow(hair, 3) & ~rails,
                    guard=guard,
                    erase=erase,
                    area=eye_area,
                ).items()
            }
        )
        details.append(
            dict(
                cx=float(cx),
                cy=float(cy),
                rx=rx,
                ry=ry,
                x=center,
                w=width,
                source=label_source,
                pigment_px=int(pigment.sum()),
                aperture_px=int(aperture.sum()),
                rail=rail,
                join=uses,
            )
        )
    features["mouth"] = ((x - mx) / 0.225) ** 2 + ((y - my) / 0.141) ** 2 < 1
    features["skin"] = skin
    features["rails"] = rails
    features["hair"] = hair
    if labels is not None:
        gold = labels == PIN
    else:
        board = np.zeros(x.shape, np.uint8)
        for poly in geo["detected_accessories"]:
            cv2.fillConvexPoly(board, np.rint(poly).astype(np.int32), 1)
        gold = board > 0
    features["gold"] = gold
    return dict(eyes=details, mouth=[float(mx), float(my)]), features
