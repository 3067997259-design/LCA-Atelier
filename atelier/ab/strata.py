"""Follow the blue separators at the knot, cuffs and bow behind the hair.

No new point or raster annotation is supplied to this program. It is a
pose-specific prior, developed on the input. These operations touch only
the uncertainty under the original line layers; unreadable fingers stay
unresolved and are not redrawn.
"""

import time
import sys

import numpy as np
from PIL import Image

from .session import utc, digest, check, save, seal, scoped
from .flat import HAIR, HAND, TOP, NECK, TIE, COLLAR, coord, marks
from .materials import source_data
from .glaze import fields, COLOURS, blurred, smooth
from .plates import rgba, quant, shrink
from .hairfield import locks, path_cost
from .seams import dark_band
from .focus import HOME
from .gaze_move import archive_source


def centres(x, y, p, d, ink, blue):
    a, b = p["R_grip"], p["L_grip"]
    mid = (a + b) * 0.5
    trunk = p["navel"] - mid
    trunk *= d / np.linalg.norm(trunk)
    # The knot lies near the edge between the two forelocks. Maximal
    # co-occurrence of the two pencil passes marks the intersection.
    start = mid + 0.113 * trunk
    g = np.clip(ink / 91, 0, 1)
    h = np.clip(blue / 94, 0, 1)
    mass = blurred(g * 0.88 + h * 0.56 + 0.50 * h * g, d * 0.077)
    distance = ((x - start[0]) ** 2 + (y - start[1]) ** 2) / (d * d)
    accept = mass * np.exp(-distance / 0.152)
    v, u = np.unravel_index(accept.argmax(), x.shape)
    return np.float32([u, v]), float(accept[v, u])


def search(energy, origin, end, width, d, bend=0.0, away=1.0, allowed=None):
    """Track the supporting line in the more stable of the two axes."""
    trans = abs(end[0] - origin[0]) > abs(end[1] - origin[1])
    x, y = (0, 1) if not trans else (1, 0)
    source = energy.T if trans else energy
    if origin[y] > end[y]:
        origin, end = end, origin
    length = source.shape[0]
    t = np.arange(length, dtype=np.float32)
    u = np.clip((t - origin[y]) / max(1.0, end[y] - origin[y]), 0, 1)
    seed = origin[x] * (1.0 - u) + end[x] * u + 4.0 * u * (1.0 - u) * d * bend
    lo, hi = round(origin[y]), round(end[y]) + 1
    lo = max(0, lo)
    hi = min(length, hi)
    gate = None
    if allowed is not None:
        gate = (allowed.T if trans else allowed)[lo:hi]
    selected = path_cost(source[lo:hi], seed[lo:hi], d * width, gate)
    value = source[np.arange(lo, hi), selected]
    line = np.pad(selected, (lo, length - hi), mode="edge").astype(np.float32)
    boundary = (np.arange(source.shape[1])[None, :] - line[:, None]) * away
    on = (t >= lo) & (t < hi)
    on = np.broadcast_to(on[:, None], boundary.shape)
    if trans:
        boundary = boundary.T
        on = on.T
    ref = dict(
        transpose=bool(trans), offset=int(lo), samples=selected.tolist(), support=float(value.mean())
    )
    return boundary, on, ref


def segment(field, lab, ink, blue, p):
    x, y, centre, axis, vertical, d, tx, ty = coord(lab.shape, p)
    at, strength = centres(x, y, p, d, ink, blue)
    idx = (x - at[0]) / d
    down = (y - at[1]) / d
    rt = np.float32([d, 0.0])
    dn = np.float32([0.0, d])
    old = field.copy()
    guide = dark_band(ink, blue, 0.785)
    draft = dark_band(ink * 0.29, blue, 1.0)
    unified = dark_band(ink, blue, 0.99)
    fore, params = locks(ink, blue, p, d)
    hair = fore[0] | fore[1]
    tracks = {}
    signed = {}

    def band(name, signal, *args, **kwargs):
        r, z, info = search(signal, *args, d=d, **kwargs)
        tracks[name] = info
        return r, z

    def fill(k, region, extent=1.0, size=1.2):
        mass = blurred(region.astype(np.float32), size) * extent
        field[:] *= 1.0 - mass[..., None]
        field[:, :, k] += mass

    # Front lock L is in front of the falling tail of the tie. The blue
    # and dark hand creases have priority within the two grip locations.
    fixed = (y > p["chin"][1] + 0.15 * d) & (y < p["hem"][1] + 0.08 * d)
    centre = (idx > -0.41) & (idx < 1.24) & (down < 1.45) & (down > -0.61) & fixed
    replace = centre & np.isin(old.argmax(2), [TIE, COLLAR])
    fill(TOP, replace, 0.952)
    # A broad dark collar follows the upper neckline from the knot to
    # the observed shoulder. Its two separated visible areas stay linked
    # to the same object under the foreground locks.
    vcut, span = band("neck", unified, at - 0.018 * dn, p["L_shoulder"], 0.149, bend=-0.057)
    taper = smooth((p["L_shoulder"][0] + 0.16 * d - x) / (0.38 * d))
    width = d * (0.265 + 0.127 * smooth(idx / 0.9)) * taper
    collar = (vcut > -0.076 * d) & (vcut < width) & (idx > -0.217) & (idx < 2.014) & fixed
    # The upper neck opening is a second line. It must be above the
    # blue lower edge of the collar, not coincident with that edge.
    near = p["L_grip"]
    upper, upper_zone = band(
        "neck-opening",
        dark_band(ink, blue, 0.31),
        at - 0.062 * rt - 0.389 * dn,
        near + 0.211 * rt - 0.627 * dn,
        0.126,
        bend=0.024,
    )
    upper_zone = upper_zone & (idx > 0.01) & (idx < 1.05)
    ledge = upper_zone & (upper >= 0) & (vcut < 0.115 * d)
    upperface = upper_zone & (upper < 0) & fixed & (idx < 0.866) & (upper > -0.399 * d)
    inside = span & fixed & (vcut < 0) & (vcut > -0.315 * d) & (idx > 0.09) & (idx < 0.957)
    fill(NECK, (inside & ~upper_zone | upperface) & ~hair, 0.873)
    fill(COLLAR, (collar | ledge) & ~hair, 0.978)
    # Fall direction is given by the sailor-cloth anchor. Recover a
    # small negative space between the two unequal tails.
    lead = p["sailor"] - at
    lead *= d / np.linalg.norm(lead)
    speed = idx * lead[0] / d + down * lead[1] / d
    cross = idx * lead[1] / d - down * lead[0] / d
    # Use only the observed strokes inside the hand-to-hem corridor.
    sliver = at + 0.157 * dn + 0.084 * rt
    point = p["sailor"] + 0.298 * dn
    mark, zone = band("falling-edge", draft, sliver, point, 0.173, bend=0.069)
    other, end = band("end-of-cloth", unified, point, p["sailor"] + 0.47 * rt - 0.095 * dn, 0.149)
    back = (cross < 0.267) & (speed > 0.056) & (speed < 1.324) & (cross > -0.379)
    tail = back & (mark >= -1) & (other < 0) & (down > -0.021) & zone
    # Where the leading edge is absent, keep the extent uncertain.
    support = (
        (speed > 0.032)
        & (speed < 1.155 - 0.66 * cross)
        & (cross < 0.204 + 0.045 * speed)
        & (cross > -0.099 - 0.067 * speed)
    )
    first = (
        (tail | (support & (mark >= -1.2)) | ((speed < 0.443) & support)) & (down < 1.14) & (down > -0.05)
    )
    first &= (other < 2) | (down < 0.736)
    second = (
        (abs(idx - 0.101 - 0.123 * down) < (0.073 + 0.056 * down))
        & (down > 0.098)
        & (down < 0.755 + 0.385 * idx)
    )
    node = (idx / 0.135) ** 2 + (down / 0.133) ** 2 < 1
    two_wings = (abs(down + 0.108 * idx) < 0.103 + 0.263 * abs(idx)) & (idx > -0.296) & (idx < 0.619)
    tie = (node | two_wings | first | second) & fixed
    # Leave a small gap between the blue tails. Keep the notch sharp
    # where it is supported by the blue line.
    notch = (mark < 1.0) & (down > 0.35) & zone & (idx > 0.231) & (idx < 0.854) & (down < 1.084) & ~second
    fill(TOP, notch & ~hair, 0.98)
    fill(TIE, tie & ~hair, 0.977, 1.0)
    fill(TOP, notch & ~hair & ~first & ~two_wings, 0.98, 0.89)
    # The front locks have a stroke on either side. Taper their width
    # lower down so the curve of the tip remains readable.
    nrows = np.arange(ink.shape[0], dtype=np.float32)
    front = np.zeros_like(hair)
    for ix, key in enumerate(("R", "L")):
        bottom = p[key + "_lock"]
        item = params[key]
        a, b = item["rows"]
        half = np.pad(
            0.5 * (np.float32(item["r"]) - np.float32(item["l"])), (a, len(nrows) - b), mode="edge"
        )
        off = np.pad(
            0.5 * (np.float32(item["r"]) + np.float32(item["l"])), (a, len(nrows) - b), mode="edge"
        )
        extent = smooth((bottom[1] + 0.025 * d - y) / (0.339 * d)) ** 0.375
        mask = fore[ix] & (abs(x - off[:, None]) < half[:, None] * (0.87 + 0.16 * extent) * extent)
        front |= mask & fixed
    fill(HAIR, front, 0.925, 0.86)
    # Far grip. Downward travel ends where the graphite hand turns into
    # the blue cuff. Isolate the finger cluster from the line through it.
    r = p["R_grip"]
    rx = (x - r[0]) / d
    ry = (y - r[1]) / d
    outside, span = band("far-palm", guide, r - 0.352 * rt - 0.235 * dn, r - 0.533 * rt + 0.61 * dn, 0.117)
    inside, valid = band(
        "far-knuckles", guide, r + 0.079 * rt - 0.245 * dn, r + 0.055 * rt + 0.391 * dn, 0.114, bend=0.19
    )
    n = rx + 0.199 * ry + 0.112
    palm = (ry > -0.277 + abs(n) * 0.263) & (ry < 0.445 - 0.25 * n) & (rx > -0.538) & (rx < 0.32)
    palm &= (outside >= -1) & ((inside < 1) | (ry > 0.32))
    wrist = (ry > 0.301) & (ry < 0.558) & (n > -0.245) & (n < 0.069)
    far_skin = (palm | wrist) & ~shrink(front, 4)
    fill(HAND, far_skin, 0.943, 1.0)
    # Material of the far arm: on this sketch the graphite outside edge
    # lies still farther out than the blue sleeve. Keep rear hair behind it.
    edge = p["R_lock"]
    cuff, side = band(
        "far-cuff", unified, r - 0.446 * rt + 0.312 * dn, edge - 0.76 * rt + 0.202 * dn, 0.175, bend=-0.168
    )
    cufftip, run = band(
        "far-elbow", draft, edge - 0.76 * rt + 0.05 * dn, edge + 0.056 * rt - 0.257 * dn, 0.118, bend=-0.082
    )
    sleeve = side & (cuff > 0) & (rx < 0.156) & (ry > 0.514 - 0.22 * rx) & (cufftip < 2)
    fill(TOP, sleeve & ~front, 0.879)
    # Near grip anchored at the graphite triangle. Competing explanations
    # of the open area next to it are retained separately in the report.
    cut = p["L_grip"]
    tip = p["L_elbow"]
    line = tip - cut
    line *= d / np.linalg.norm(line)
    vx = (x - cut[0]) / d
    vy = (y - cut[1]) / d
    n = vx * line[1] / d - vy * line[0] / d
    t = vx * line[0] / d + vy * line[1] / d
    wrist = (n / 0.272) ** 2 + ((t - 0.284) / 0.582) ** 2 < 1
    pad = ((n - 0.154) / 0.285) ** 2 + ((t - 0.425) / 0.471) ** 2 < 1
    clipped = (t < 0.851) & (t > -0.233 + 0.115 * abs(n))
    fingers = (abs(vy + 0.072) < 0.145) & (vx > -0.248) & (vx < 0.226)
    chosen = ((wrist | pad) & clipped) | fingers
    fill(HAND, chosen, 0.958, 1.0)
    # Recover the tress under the fingers from evidence in both pencil layers.
    beneath = front & (vy > 0.179 - 0.103 * vx) & (vx < 0.27 - 0.157 * vy)
    fill(HAIR, beneath, 0.972, 1.2)
    lost = front & (vy > 0.108) & (vy < 0.807) & (vx < 0.497) & (vx > -0.17)
    sleeve, ok = band(
        "near-cuff", draft, cut + 0.201 * rt + 0.89 * dn, cut + 0.951 * rt + 0.351 * dn, 0.163, bend=0.152
    )
    blouse = (sleeve > 0) & ok & (vy < 1.27) & (vx < 1.146)
    fill(TOP, blouse & ~front, 0.921)
    joint = old[:, :, HAND] > 0.33
    ambiguous = lost | ((joint != chosen) & (abs(vx) < 0.507) & (abs(vy) < 0.955))
    # Put the visible boundary on the blue cuff; keep the tress on the
    # same side of the hand when the blue and graphite meet.
    on_arm = (sleeve < 0) & ok & (t > 0.145) & (vx < 0.828) & (n < 0.358) & (vy > 0.036)
    fill(HAND, on_arm & ~beneath, 0.908, 0.94)
    fill(HAIR, (front & ~chosen & ~on_arm & ~far_skin), 0.91, 0.85)
    # A separate depth cue for the trim; it remains under the same graphite.
    stripe = (
        np.exp(-(((upper - 0.061 * d) / (0.018 * d)) ** 2)) * field[:, :, COLLAR] * (idx < 0.821) * 0.933
    )
    field /= np.maximum(field.sum(axis=2, keepdims=True), 1e-6)
    signed.update(tie=tie, front=front, palm=far_skin | chosen, risk=ambiguous, stripe=stripe)
    return field, signed, dict(knot=at.tolist(), support=strength, paths=tracks, manual=len(p))


def test(tag):
    folder = scoped(HOME, tag)
    folder.mkdir()
    t = time.monotonic()
    lab, ink, blue, j = source_data()
    raw = HOME / "wash-05"
    original = fields(raw, lab, ink, blue)
    mat, groups, details = segment(original.copy(), lab, ink, blue, marks())
    archive_source(folder, __file__, "seams.py", "hairfield.py", "glaze.py")
    check(np.isfinite(mat).all() and abs(mat.sum(2) - 1.0).max() < 0.0001, "Invalid field")
    for name, m in groups.items():
        Image.fromarray(quant(m * 255)).save(folder / (name + ".png"))
    labels = mat.argmax(2)
    Image.fromarray(labels.astype(np.uint8)).save(folder / "labels.png")
    with (folder / "field.npz").open("xb") as f:
        np.savez_compressed(f, data=mat.astype(np.float16))
    base = Image.fromarray(quant(mat @ COLOURS)).convert("RGBA")
    base.save(folder / "ground.png")
    from .session import source

    base.alpha_composite(rgba((110, 99, 135), blue * 0.244))
    base.alpha_composite(Image.open(source("ink")).convert("RGBA"))
    base.save(folder / "lead.png")
    save(
        folder / "paths.json",
        dict(
            at=utc(),
            elapsed=time.monotonic() - t,
            observations=details,
            region_changes=int((original.argmax(2) != labels).sum()),
            ambiguous=int(groups["risk"].sum()),
            original=digest(raw / "field.npz"),
            result=digest(folder / "field.npz"),
            planning="source-specific blue/black boundary test. No extra clicks. No reference colours.",
        ),
    )
    print(details["knot"], np.sum(original.argmax(2) != labels), flush=True)
    seal(folder)


if __name__ == "__main__":
    test(sys.argv[1])
