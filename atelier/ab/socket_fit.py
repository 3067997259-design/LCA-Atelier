"""Independent assembly of the eyes and the support below the fringe.
This is downstream of the author's first intervention. Original results,
aperture estimates and the first sockets remain available for comparison.
"""

import time
import sys

import numpy as np
from PIL import Image

from .session import WORK, scoped, check, utc, save, seal, digest
from .gaze_move import frame, prepare, project, archive_source, remap
from .gaze_fit import soften, X, Y
from .reseat import clean_plate, put_eyes, travel
from .contour import estimate_chin, displacement
from .spacing import facts, registered, guard
from .plates import quant, rgb, changes, pixel_sha
from .focus import HOME, matrix


def tissue(a, e, level):
    """Pick up the entire lower lash, including the faint detached tips."""
    iris, cx, u, cur, w, line, top, floor, gap = frame(e)
    skin, cap, trace = clean_plate(a, e, level)
    i, j = e["lash"]["medial"], e["lash"]["temporal"]
    lower = soften((X - (cx + iris["rx"] * 0.12)) / 18.0)
    # On a pencil sketch the lower lid includes separated strokes beyond
    # the eyeball. Their position is not the bottom of the iris at the
    # corresponding x position.
    active = soften((j + 14.0 - X) / 11.0) * lower
    arc = floor + 9.0 - 5.0 * ((X - cx) / 60.0) ** 2
    # Cap when reaching cheek hatching below. Turn inwards at the canthus.
    xl = soften((X - i + 7.0) / 8.0)
    rest = xl * active * soften((arc - Y) / 8.0) * soften((Y - top - 1.0) / 13.0)
    late = soften((Y - top - 19.0) / 14.0) * soften((floor + 16.0 - Y) / 9.0) * active
    cap = np.maximum(cap, np.maximum(rest, late))
    return skin, cap, trace


def separation(im, s, fit):
    blank, patch, traces = project(im, s, fit, tissue, 1.0)
    pin = guard(im, s)
    mask = np.asarray(patch.getchannel("A"))
    mask = np.where(pin, 0, mask)
    blank = Image.composite(im, blank, Image.fromarray((pin * 255).astype(np.uint8)))
    return blank, mask, traces, pin


def texture(paper, x, y):
    return Image.fromarray(quant(remap(rgb(paper), x, y))).convert("RGBA")


def fit_once(im, s, fit):
    bounds = facts(im, s, fit)
    chin = estimate_chin(im, s)
    blank, mask, trace, pin = separation(im, s, fit)
    return dict(bounds=bounds, chin=chin, blank=blank, mask=mask, trace=trace, pin=pin)


def balance(im, s, fit, parts, ratio=0.75, slim=0.105, rise=0.044):
    geo, chin = parts["bounds"], parts["chin"]
    pin = parts["pin"]
    offset = travel(geo, ratio)
    mapx, mapy, report = displacement(im.size, s, geo, chin, slim, rise, pin)
    skin = texture(parts["blank"], mapx, mapy)
    head, proof = put_eyes(im, skin, parts["mask"], pin, s, geo, offset)
    interval = (geo["space"] - 2 * offset) / geo["eye_width"]
    check(not changes(head, im)[pin].any(), "Gold pin moved")
    check(not any(item["different"] for item in proof["eyes"]), "Iris colour changed")
    return dict(
        im=head,
        skin=skin,
        mask=parts["mask"],
        pin=pin,
        mx=mapx,
        my=mapy,
        offset=offset,
        report=dict(
            ratio=interval, target=ratio, slim=slim, rise=rise, motion=offset, proof=proof, surface=report
        ),
    )


PAIRS = {
    "s1": (0.77, 0.10, 0.025),
    "s2": (0.71, 0.125, 0.045),
    "s3": (0.66, 0.14, 0.075),
}


def trial(tag):
    d = scoped(HOME, tag)
    d.mkdir()
    t = time.monotonic()
    archive_source(
        d, __file__, "gaze_fit.py", "gaze_move.py", "edge_lock.py", "spacing.py", "contour.py", "reseat.py"
    )
    rows = {}
    boards = {}
    for k, im, s, fit in prepare():
        parts = fit_once(im, s, fit)
        boards[k + " original"] = registered(im, s, 132)
        results = {}
        for name, values in PAIRS.items():
            res = balance(im, s, fit, parts, *values)
            label = k + "-" + name
            shot = res["im"]
            shot.save(d / (label + ".png"))
            if name == "s2":
                res["skin"].save(d / (k + "-ground.png"))
                Image.fromarray(res["mask"]).save(d / (k + "-mask.png"))
            boards[label] = registered(shot, s, 132)
            results[name] = dict(pixels=pixel_sha(shot), **res["report"])
        rows[k] = dict(original=pixel_sha(im), bounds=parts["bounds"], jaw=parts["chin"], photos=results)
        print(k, [round(v["ratio"], 2) for v in results.values()], flush=True)
    for arm in ("Q0", "Q1", "Q2"):
        matrix({k: p for k, p in boards.items() if arm in k}, len(PAIRS) + 1).save(d / (arm + ".png"))
    save(
        d / "report.json",
        dict(
            at=utc(),
            elapsed=time.monotonic() - t,
            rows=rows,
            feedback=digest(WORK / "feedback-01.json"),
            status="Post-steering variations",
        ),
    )
    seal(d)


if __name__ == "__main__":
    trial(sys.argv[1])
