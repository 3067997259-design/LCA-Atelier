"""A1 source-line flatting. No ink reconstruction and no external colour pixels.

The character-specific landmarks come solely from the archived intake. Geometry
below ranks regions, it never replaces a visible contour. Reference calibration,
not a claim that we have learned semantic segmentation.
"""

import shutil
import time
import numpy as np
import cv2
from PIL import Image

from .plates import quant, rgba, grow, save_ora, thumbnail, pixel_sha
from .session import WORK, source, check, save, read, seal, utc

PAPER, HAIR, FACE, EYE, IRIS, EAR, HAND, NECK, TOP, COLLAR, BOW, TIE, PIN, UNDONE = range(14)
NAMES = [
    "paper",
    "hair",
    "face",
    "eye_white",
    "iris",
    "ear",
    "hand",
    "neck",
    "blouse",
    "sailor",
    "blue_bow",
    "tie",
    "barrette",
    "undetermined",
]
RGB = np.array(
    [
        (255, 254, 252),
        (238, 216, 193),
        (255, 235, 223),
        (255, 252, 247),
        (127, 161, 135),
        (251, 220, 206),
        (255, 234, 222),
        (255, 232, 219),
        (250, 244, 234),
        (93, 101, 133),
        (186, 187, 219),
        (102, 111, 145),
        (244, 207, 119),
        (255, 254, 252),
    ],
    np.uint8,
)


def marks():
    keys = (
        "crown chin lips R_lash R_inner R_iris L_lash L_outer L_iris ear "
        "barrette_top barrette_end R_cheek L_cheek R_grip L_grip R_lock L_lock "
        "sailor hem navel bow_tip bow_outer bow_tail R_shoulder L_shoulder L_elbow"
    ).split()
    m = read(source("observations"))["marks"]
    return {k: np.array(m[k]["drawn"], np.float32) for k in keys}


def axis(p):
    u = p["L_iris"] - p["R_iris"]
    return (
        (p["L_iris"] + p["R_iris"]) * 0.5,
        u,
        np.array([-u[1], u[0]], np.float32),
        float(np.linalg.norm(u)),
    )


def thin(raw):
    """Zhang–Suen thinning used only to find candidate ends of a stroke."""
    a = raw.astype(np.uint8)
    for _ in range(16):
        count = 0
        for j in range(2):
            t = np.pad(a, 1)
            nb = [
                t[:-2, 1:-1],
                t[:-2, 2:],
                t[1:-1, 2:],
                t[2:, 2:],
                t[2:, 1:-1],
                t[2:, :-2],
                t[1:-1, :-2],
                t[:-2, :-2],
            ]
            n = sum(nb)
            k = sum(((x == 0) & (y == 1)).astype(np.uint8) for x, y in zip(nb, nb[1:] + nb[:1]))
            top, right, bottom, left = nb[::2]
            if j == 0:
                safe = (top * right * bottom == 0) & (right * bottom * left == 0)
            else:
                safe = (top * right * left == 0) & (top * bottom * left == 0)
            kill = (a > 0) & (n >= 2) & (n <= 6) & (k == 1) & safe
            count += int(kill.sum())
            a[kill] = 0
        if not count:
            break
    return a


def bridge(ink, blue, unit):
    from itertools import combinations

    s = thin(ink >= 64)
    ends = np.argwhere((s == 1) & (cv2.filter2D(s, -1, np.ones((3, 3), np.uint8)) == 2))
    tangent = []
    for e in ends:
        point = e.copy()
        last = e.copy()
        for _ in range(max(5, round(unit * 0.09))):
            y, x = point
            if x < 1 or y < 1 or y >= s.shape[0] - 1 or x >= s.shape[1] - 1:
                break
            nb = np.argwhere(s[y - 1 : y + 2, x - 1 : x + 2]) + point - 1
            cand = [q for q in nb if np.any(q != last) and np.any(q != point)]
            if len(cand) != 1:
                break
            last, point = point, cand[0]
        t = e - point
        tangent.append(t / max(1, np.linalg.norm(t)))
    proposals = []
    for i, j in combinations(range(len(ends)), 2):
        a, b = ends[i], ends[j]
        distance = np.linalg.norm(a - b)
        if distance < 3 or distance > unit * 0.18:
            continue
        angle = (b - a) / distance
        ca, cb = angle @ tangent[i], -angle @ tangent[j]
        y, x = np.rint(np.linspace(a, b, int(distance) + 1)).astype(int)[2:-2].T
        if len(y) == 0 or (ink[y, x] > 135).any():
            continue
        support = float(np.mean(blue[y, x] > 35))
        score = ca + cb + support * 0.72 - distance / unit * 3
        if min(ca, cb) > 0.45 and score > 1.08:
            proposals.append((score, i, j, support))
    used = set()
    links = []
    wall = np.zeros_like(s)
    for score, i, j, support in sorted(proposals, reverse=True):
        if i in used or j in used:
            continue
        a, b = ends[i, ::-1], ends[j, ::-1]
        links.append(dict(start=a.tolist(), end=b.tolist(), blue=support, score=float(score)))
        cv2.line(wall, a, b, 255, 2)
        used.update((i, j))
    return wall, links


def domains(barrier, n=1):
    if n:
        barrier = grow(barrier, n)
    _, label, stats, centers = cv2.connectedComponentsWithStats((~barrier).astype(np.uint8), connectivity=4)
    return label, stats, centers


def leakage(ink, blue, joins):
    items = []
    for t in (20, 48, 90, 128):
        for method, barrier in (
            ("ink", ink),
            ("ink_blue", np.maximum(ink, blue)),
            ("hidden", np.maximum(np.maximum(ink, blue), joins)),
        ):
            lab, s, _ = domains(barrier >= t, 0)
            k = lab[304, 279]
            check(k != 0, "Test cheek is not interior")
            box = s[k]
            edge = bool(
                box[0] == 0
                or box[1] == 0
                or box[0] + box[2] == lab.shape[1]
                or box[1] + box[3] == lab.shape[0]
            )
            items.append(
                dict(
                    t=t,
                    method=method,
                    area=int(box[4]),
                    touches_edge=edge,
                    other_points_in=[bool(lab[y, x] == k) for x, y in ((255, 340), (302, 329))],
                )
            )
    return items


def coord(shape, p):
    y, x = np.mgrid[0 : shape[0], 0 : shape[1]].astype(np.float32)
    c, u, v, d = axis(p)
    a = ((x - c[0]) * u[0] + (y - c[1]) * u[1]) / (d * d)
    b = ((x - c[0]) * v[0] + (y - c[1]) * v[1]) / (d * d)
    return x, y, c, u, v, d, a, b


def curve_distance(x, y, *path):
    result = np.full(x.shape, 1e6, np.float32)
    for start, end in zip(path, path[1:]):
        vx, vy = end - start
        dx, dy = x - start[0], y - start[1]
        t = np.clip((dx * vx + dy * vy) / (vx * vx + vy * vy), 0, 1)
        np.minimum(result, (dx - t * vx) ** 2 + (dy - t * vy) ** 2, out=result)
    return np.sqrt(result)


def hull(shape, *pts):
    a = np.zeros(shape, np.uint8)
    cv2.fillConvexPoly(a, cv2.convexHull(np.rint(pts).astype(np.int32)), 1)
    return a.astype(bool)


def prior(shape, p):
    """Topological voting hints. Parameters are widths in interocular units."""
    x, y, c, u, v, d, a, b = coord(shape, p)
    h = np.full(shape, UNDONE, np.uint8)
    center = (p["crown"] + p["chin"]) / 2
    head = ((x - center[0]) / (1.62 * d)) ** 2 + ((y - center[1]) / (1.51 * d)) ** 2 < 1.08
    # The exterior is always determined by reachability from the canvas boundary.
    ribbon = hull(
        shape,
        p["bow_tip"],
        p["bow_outer"],
        p["bow_tail"],
        p["L_elbow"],
        p["L_shoulder"],
        p["crown"],
        p["crown"] - v * 0.26,
    )
    h[ribbon] = BOW
    shoulder = (p["R_shoulder"] + p["L_shoulder"]) / 2
    side = np.array([1, 0], np.float32) * d
    down = np.array([0, 1], np.float32) * d
    center_x = shoulder[0] + (p["navel"][0] - shoulder[0]) * np.clip(
        (y - shoulder[1]) / (p["navel"][1] - shoulder[1]), 0, 1
    )
    body = (np.abs(x - center_x) < 1.40 * d) & (y >= shoulder[1] - 0.26 * d)
    upper = y < p["hem"][1]
    h[body & upper] = TOP
    h[body & ~upper] = NECK
    # Side locks and the far volume use separate paths from the shoulder silhouette.
    far = curve_distance(
        x,
        y,
        p["R_shoulder"],
        p["R_grip"] - 0.38 * side,
        p["R_lock"] - 0.82 * side,
        p["R_lock"] - 0.61 * side + down * 0.74,
    )
    h[far < 0.76 * d] = HAIR
    for hand in ["R", "L"]:
        grip = p[hand + "_grip"]
        shoulder_key = p[hand + "_shoulder"]
        if hand == "L":
            end = p["L_elbow"]
            sleeve = (curve_distance(x, y, grip, end, shoulder_key) < 0.51 * d) & (y > shoulder_key[1])
        else:
            end = (p["R_grip"] + p["R_lock"]) * 0.5 - side * 0.53 + down * 0.34
            sleeve = (curve_distance(x, y, grip, end) < 0.53 * d) & (y > grip[1])
        h[sleeve] = TOP
    collar_guide = hull(shape, p["R_shoulder"], p["L_shoulder"], p["sailor"])
    h[collar_guide] = COLLAR
    h[
        hull(
            shape,
            p["chin"] - 0.42 * u,
            p["chin"] + 0.58 * u,
            p["sailor"] - 0.42 * down,
            p["R_shoulder"] + 0.39 * side,
        )
    ] = NECK
    h[(curve_distance(x, y, p["sailor"] - 0.42 * down, p["sailor"] + 0.26 * down) < 0.31 * d) & upper] = TIE
    h[head] = HAIR
    for hand in ["R", "L"]:
        grip = p[hand + "_grip"]
        tip = p[hand + "_lock"]
        shoulder_key = p[hand + "_shoulder"]
        root = p["R_lash"] - 0.61 * u if hand == "R" else p["ear"]
        mid = (grip + tip) / 2 + 0.18 * side
        lock = curve_distance(x, y, root, shoulder_key, grip, mid, tip)
        h[lock < d * (0.35 if hand == "R" else 0.47)] = HAIR
        wrist = grip + (0.09 if hand == "R" else 0.55) * side + 0.69 * down
        hand_shape = curve_distance(x, y, grip, wrist) < 0.265 * d
        h[hand_shape] = HAND
    # Front surface and ear. A face fragment is selected by interior vote in partition().
    face = hull(
        shape,
        p["chin"],
        p["R_cheek"],
        p["R_iris"] - 0.31 * u,
        p["R_lash"],
        p["L_lash"],
        p["L_outer"],
        p["L_cheek"] + 0.30 * v,
    )
    h[face] = FACE
    h[((x - p["ear"][0]) / (0.21 * d)) ** 2 + ((y - p["ear"][1] - 0.31 * d) / (0.44 * d)) ** 2 < 1] = EAR
    h[(a > -0.87) & (a < 0.93) & (np.abs(b) < 0.22) & (np.abs(a) > 0.20)] = EYE
    return h


def propagate(labels):
    """Reach under ink with the nearest interior. No changes to source ink."""
    empty = (labels == 0).astype(np.uint8)
    _, idx = cv2.distanceTransformWithLabels(empty, cv2.DIST_L2, 5, labelType=cv2.DIST_LABEL_PIXEL)
    lookup = np.zeros(int(idx.max()) + 1, np.int32)
    lookup[idx[empty == 0]] = labels[empty == 0]
    return lookup[idx]


def partition(ink, blue, hidden, p):
    size = ink.shape
    x, y, c, u, v, d, a, b = coord(size, p)
    prior_labels = prior(size, p)
    line = np.maximum(np.maximum(ink, blue), hidden)
    records = []
    votes = []
    for cutoff, radius in [(48, 1), (30, 1), (64, 1), (48, 2)]:
        lab, stats, centers = domains(line >= cutoff, radius)
        n = len(stats)
        count = np.bincount((lab * len(NAMES) + prior_labels).ravel(), minlength=n * len(NAMES)).reshape(
            n, -1
        )
        strongest = np.argmax(count, axis=1)
        vote = strongest.copy()
        # Keep the pupil interior selected by the neighbouring free pixels.
        irises = []
        for side in ("R", "L"):
            ctr = p[side + "_iris"]
            dist = np.linalg.norm(centers - ctr, axis=1)
            viable = (dist < 0.17 * d) & (stats[:, 4] > d**2 * 0.009) & (stats[:, 4] < d**2 * 0.132)
            if np.any(viable):
                chosen = int(np.argmax(viable * stats[:, 4] / (1 + dist * 0.08)))
                irises.append(chosen)
        for i, (left, top, w, h, area) in enumerate(stats):
            if i == 0:
                continue
            if left == 0 or top == 0 or left + w >= size[1]:
                vote[i] = PAPER
            elif top + h == size[0] and abs(centers[i][0] - p["navel"][0]) > d * 1.7:
                vote[i] = PAPER
            elif i in irises:
                vote[i] = IRIS
            elif vote[i] == EYE and (w > d * 0.6 or h > d * 0.65 or area > 0.16 * d * d):
                vote[i] = FACE if count[i, FACE] > count[i, HAIR] else HAIR
            elif vote[i] == HAND and area > d**2 * 0.48:
                vote[i] = TOP
            elif vote[i] == UNDONE and top + h < size[0] and area < d * d * 0.45:
                if centers[i][1] < p["chin"][1]:
                    vote[i] = BOW if centers[i][0] > p["ear"][0] or centers[i][1] < p["crown"][1] else HAIR
            elif vote[i] in {TOP, COLLAR, FACE, HAIR, BOW, NECK, HAND}:
                second = np.partition(count[i], -2)[-2]
                if (count[i, vote[i]] - second) / area < 0.05 and area > d * d * 0.15:
                    vote[i] = UNDONE
        closest = propagate(lab)
        votes.append(vote[closest])
        if not records:
            records = [
                dict(
                    id=i,
                    a=int(stage[4]),
                    rect=stage[:4].tolist(),
                    center=centers[i].tolist(),
                    votes={NAMES[j]: int(v) for j, v in enumerate(count[i]) if v},
                    chosen=NAMES[vote[i]],
                )
                for i, stage in enumerate(stats)
                if i > 0
            ]
    labels = votes[0].astype(np.uint8)
    disagree = np.count_nonzero(np.array(votes) != labels, axis=0)
    # An alternate closure may identify newly isolated regions. Require support
    # of two partitions and never cover a disputed mass automatically.
    alt = (votes[1] == votes[2]) & (votes[2] == votes[3]) & (disagree == 3)
    labels[alt] = votes[1][alt]
    uncertain = (disagree >= 2) & ~alt & (labels != IRIS)
    seeds = (labels == UNDONE) | uncertain
    unresolved = (labels == UNDONE) | ((disagree == 3) & ~alt & ~grow(ink > 55, 3))
    labels[unresolved] = UNDONE
    # A gold clip belongs to the original lock. Use both archived endpoints to
    # test a stroke capsule inside the hair, in the original coordinate frame.
    pin = curve_distance(x, y, p["barrette_top"], p["barrette_end"])
    clip = (pin <= 0.047 * d) & grow(labels == HAIR, 4)
    labels[clip] = PIN
    return labels, records, seeds, prior_labels


def compose(folder, im, labels, ink, blue, hidden, extra=None):
    # Pixel ownership is disjoint, including pixels beneath the original lines.
    stack = [("00 · paper", Image.new("RGB", im.size, tuple(RGB[PAPER])))]
    for i, name in enumerate(NAMES):
        if i not in {PAPER, UNDONE} and np.any(labels == i):
            stack.append((f"{i:02d} · {name}", rgba(RGB[i], (labels == i) * 255)))
    if extra:
        stack.extend(extra)
    stack.extend(
        [
            ("80 · original graphite", ink),
            ("90 · construction (off)", blue, False),
            ("91 · fill barriers (off)", rgba((177, 45, 131), hidden), False),
            ("92 · imported crop (off)", im, False),
        ]
    )
    return stack


def flatting():
    t = time.monotonic()
    im = Image.open(source("clean")).convert("RGB")
    graphite = Image.open(source("ink")).convert("RGBA")
    construction = Image.open(source("blue")).convert("RGBA")
    ink = np.array(graphite.getchannel("A"))
    blue = np.array(construction.getchannel("A"))
    p = marks()
    _, _, _, d = axis(p)
    folder = WORK / "flat"
    folder.mkdir()
    shutil.copyfile(__file__, folder / "source.py")
    joints, links = bridge(ink, blue, d)
    leaks = leakage(ink, blue, joints)
    hidden = np.maximum(np.maximum(ink, blue), joints)
    lab, areas, unsure, initial = partition(ink, blue, joints, p)
    area = {k: int((lab == i).sum()) for i, k in enumerate(NAMES)}
    check(all(area[k] > 0 for k in ("blouse", "face", "hair", "iris")), "Missing region")
    Image.fromarray(hidden).save(folder / "barrier.png")
    Image.fromarray(joints).save(folder / "joins.png")
    Image.fromarray(lab).save(folder / "labels.png")
    Image.fromarray(RGB[lab]).save(folder / "bases.png")
    Image.fromarray(RGB[initial]).save(folder / "priors.png")
    Image.fromarray(quant((unsure | (lab == UNDONE)) * 255)).save(folder / "unresolved.png")
    stack = compose(folder, im, lab, graphite, construction, hidden)
    out = save_ora(folder, "flat", stack)
    thumbnail(out).save(folder / "thumbnail.png")
    check(
        pixel_sha(out)
        == pixel_sha(Image.alpha_composite(Image.fromarray(RGB[lab]).convert("RGBA"), graphite)),
        "Graphite composition changed",
    )
    overlay = out.copy()
    overlay.alpha_composite(rgba((243, 164, 0), unsure * 95))
    overlay.alpha_composite(rgba((223, 49, 68), (lab == UNDONE) * 139))
    overlay.save(folder / "uncertainty.png")
    save(folder / "areas.json", areas)
    info = dict(
        when=utc(),
        t=time.monotonic() - t,
        regions=len(areas),
        area=area,
        unfilled=int(area["undetermined"]),
        ambiguous=int(unsure.sum()),
        graphite_sha256=pixel_sha(graphite),
        manual_landmarks_from_intake=list(p),
        post_freeze_hand_marks=0,
        hidden_joins=links,
        leakage=leaks,
        ink_equal=True,
        colors={k: RGB[i].tolist() for i, k in enumerate(NAMES)},
    )
    save(folder / "report.json", info)
    seal(folder)
    print(info["area"], "ambiguous", info["ambiguous"], "joins", len(links), "time", info["t"])
