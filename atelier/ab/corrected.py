"""All nine corrected prototypes. Unscored; duration includes validation and export."""

import sys
import shutil
import time
from pathlib import Path

import cv2
import numpy as np
from PIL import Image

from ..common import verify
from .session import WORK, save, scoped, check, seal, utc, digest
from .plates import changes, rgb, pixel_sha, diff_plate, save_ora
from .gaze_move import prepare, archive_source
from .gaze_fit import initial
from .doze import eyelids
from .speech import take, lip_patch, LIPS
from .page import look
from .focus import HOME, matrix
from .spacing import registered
from .sight import pair_lids
from .portrait_player import STATES, unroll, reconstruct, signature
from .portrait_masks import glass, image_change, through, extra


TRACKS = {
    "page left": (0.464, 0.872, -0.043),
    "page centre": (0.492, 0.909, 0.0),
    "page right": (0.464, 0.872, 0.043),
}


def confirm_eyes(base, after, geometry, motion):
    """Locate open eyes by template match on the final file, independently of
    the mask. The core comparison is exact, not an appearance score.
    """
    before = rgb(base)
    target = rgb(after)
    checks = []
    equal = True
    for i, o in enumerate(geometry["eyes"]):
        cx, cy = o["x"], o["y"]
        rx, ry = o["rx"], o["ry"]
        x0, y0 = round(cx - 0.515 * rx), round(cy - 0.475 * ry)
        x1, y1 = round(cx + 0.515 * rx), round(cy + 0.475 * ry)
        pattern = before[y0:y1, x0:x1]
        scan = int(round(0.22 * geometry["iris_sep"]))
        tile = target[y0 - 7 : y1 + 7, x0 - scan : x1 + scan]
        result = cv2.matchTemplate(tile, pattern, cv2.TM_CCOEFF_NORMED)
        _, peak, _, (px, py) = cv2.minMaxLoc(result)
        ux, uy = int(px - scan), int(py - 7)
        expected = (1 if i == 0 else -1) * motion
        check(ux == expected and uy == 0, "Unexpected eye correspondence")
        diff = int(np.any(target[y0 + uy : y1 + uy, x0 + ux : x1 + ux] != pattern, axis=2).sum())
        equal &= diff == 0
        checks.append(
            dict(
                translation=[ux, uy],
                correlation=float(peak),
                different=diff,
                samples=int(pattern.shape[0] * pattern.shape[1]),
                source=[x0, y0, x1, y1],
            )
        )
    check(equal, "Iris texture drift")
    return checks


def plates(im, s, fit, parts, props):
    overlays = {}
    info = {}
    overlays["under lids"] = image_change(props["im"], props["closed"])
    for tag, (a, b, c) in TRACKS.items():
        overlays[tag], info[tag] = look(im, s, fit, props, (a, b, c))
    for name, kind in [("quiet lids", "blink"), ("soft lids", "rest"), ("happy lids", "warm")]:
        overlays[name], info[name] = eyelids(im, s, fit, props, kind)
    overlays["release brow"], overlays["soft cheek"], info["muscles"] = extra(im, s, fit, parts, props)
    for name in LIPS:
        label = "lip " + name
        overlays[label], info[label] = lip_patch(props["im"], s, props["lip"], name)
    return overlays, info


def freeze_parts(im, s, fit, parts, props, d):
    zones, gates = glass(im, s, fit, parts, props)
    base = props["im"]
    overlays, details = plates(im, s, fit, parts, props)
    groups = [("parent", base)]
    record = {}
    for name, overlay in overlays.items():
        raw = np.asarray(overlay.getchannel("A")) > 0
        scope = zones.scope(name)
        stamp = through(overlay, scope)
        kept = np.asarray(stamp.getchannel("A")) > 0
        check(kept.any(), "Empty patch " + name)
        crop = overlay.getbbox()
        src = "before-clip-" + name.replace(" ", "-") + ".png"
        overlay.crop(crop).save(d / src)
        record[name] = dict(
            box=crop,
            path=src,
            proposed=int(raw.sum()),
            outside_before=int((raw & ~scope).sum()),
            outside_after=int((kept & ~scope).sum()),
            retained=int(kept.sum()),
        )
        groups.append((name, stamp, False))
    for name, m in vars(zones).items():
        Image.fromarray(m.astype(np.uint8) * 255).save(d / ("scope-" + name + ".png"))
    return groups, zones, dict(paint=details, limits=record, areas=zones.areas(), detections=gates)


def mechanism(d, im, props):
    # Three independently reloadable layers. Hide both deltas to return to
    # the original drawing and leave the intervention completely reversible.
    ground = props["skin"]
    shift = image_change(im, ground)
    eyes = image_change(ground, props["im"])
    result = save_ora(d, "proportion", [("unadjusted", im), ("under shifted eyes", shift), ("eyes", eyes)])
    check(pixel_sha(result) == pixel_sha(props["im"]), "Mismatch on reopening proportions")
    return dict(ground=pixel_sha(ground), surface=shift.getbbox(), eyes=eyes.getbbox())


def pose(k, im, s, fit, root):
    started = time.monotonic()
    d = scoped(root, k)
    d.mkdir()
    check(initial(im, s) == fit, "Different extracted eye")
    parts, props = take(im, s, fit)
    base = props["im"]
    # The new mouth rule and expression work must not drift the corrected head.
    parent_file = HOME / "jaw-01" / (k + "-ease.png")
    check(pixel_sha(Image.open(parent_file)) == pixel_sha(base), "New jaw geometry")
    checks = confirm_eyes(im, base, parts["bounds"], props["offset"])
    repeat = pair_lids(base)
    preparation = time.monotonic() - started
    original = pixel_sha(im)
    rebuild = mechanism(d, im, props)
    stack, zones, details = freeze_parts(im, s, fit, parts, props, d)
    proof = save_ora(d, "acting", stack)
    check(pixel_sha(base) == pixel_sha(proof), "Default exposure changed")
    archive = digest(d / "acting.ora")
    parent = pixel_sha(base)
    proj = unroll(d / "acting.ora", archive, parent)
    steps = {}
    for state, layers in STATES.items():
        begin = time.monotonic()
        sample = reconstruct(proj, layers)
        delta = time.monotonic() - begin
        diff = changes(base, sample)
        allowed = np.zeros_like(zones.eye)
        for layer in layers:
            allowed |= zones.scope(layer)
        counts = {name: int((diff & getattr(zones, name)).sum()) for name in ("chin", "hair", "pin")}
        check(not any(counts.values()), "Touched a locked region")
        check(not (diff & ~allowed).any(), "Edited outside gesture")
        check(diff.any() or state == "listen", "Lost gesture")
        if state in {"first", "down", "last", "blink"}:
            check(not (diff & zones.lip).any(), "Mouth moved with fixation")
        sample.save(d / (state + ".png"))
        steps[state] = dict(
            layers=layers,
            seconds=delta,
            rendered=signature(sample),
            n=int(diff.sum()),
            outside=int((diff & ~allowed).sum()),
            locked=counts,
        )
    diff_plate(im, base).save(d / "shape-difference.png")
    diff_plate(base, Image.open(d / "relief.png")).save(d / "relief-difference.png")
    time_s = time.monotonic() - started
    report = dict(
        key=k,
        archive=archive,
        parent=parent,
        source=original,
        at=utc(),
        elapsed_s=time_s,
        preparation_s=preparation,
        eyes=checks,
        measurements=parts["bounds"],
        redetected=repeat,
        face=props["report"],
        turn=props["jaw"],
        mouth=props["cross"],
        fold=props["fold"],
        reconstruction=rebuild,
        actions=details,
        steps=steps,
        status="after the author's intervention. Not eligible for either trial arm.",
    )
    save(d / "cast.json", report)
    seal(d)
    return report


def build(tag):
    t = time.monotonic()
    d = scoped(HOME, tag)
    d.mkdir()
    verify(HOME / "jaw-01")
    archive_source(
        d,
        __file__,
        "speech.py",
        "doze.py",
        "page.py",
        "socket_fit.py",
        "contour.py",
        "jawline.py",
        "reseat.py",
        "gaze_fit.py",
        "gaze_move.py",
        "portrait_masks.py",
        "tender.py",
        "fold.py",
        "spacing.py",
        "edge_lock.py",
        "breath.py",
        "sight.py",
    )
    shutil.copyfile(Path(__file__).with_name("portrait_player.py"), d / "replay.py")
    views = {}
    results = {}
    for k, im, s, fit in prepare():
        r = pose(k, im, s, fit, d)
        print(
            k,
            round(r["elapsed_s"], 2),
            r["face"]["motion"],
            round(r["face"]["ratio"], 3),
            round(r["mouth"]["deviation_px"], 2),
            flush=True,
        )
        for name in ("before", *STATES):
            pic = im if name == "before" else Image.open(d / k / (name + ".png"))
            views[k + "  " + name] = registered(pic, s, 123)
        results[k] = dict(
            source=r["source"],
            corrected=r["parent"],
            readback=r["eyes"],
            ratio=r["face"]["ratio"],
            elapsed=r["elapsed_s"],
            archive=r["archive"],
            seal=digest(d / k / "SHA256.json"),
        )
    for arm in ("Q0", "Q1", "Q2"):
        for title, states in (
            ("story", ("before", "listen", "down", "relief", "warm")),
            ("lids", ("listen", "blink", "air", "rest", "warm")),
            ("scan", ("listen", "first", "down", "last", "reading_smile")),
            ("mouth", ("listen", "small_smile", "reply", "rest", "air")),
        ):
            matrix(
                {
                    k + "  " + phase: views[k + "  " + phase]
                    for k in results
                    if arm in k
                    for phase in states
                },
                len(states),
            ).save(d / (arm + "-" + title + ".png"))
    save(
        d / "project.json",
        dict(
            at=utc(),
            duration_s=time.monotonic() - t,
            rows=results,
            actions=STATES,
            settings=TRACKS,
            feedback=digest(WORK / "feedback-01.json"),
            sampled=0,
            author_adopted=None,
            scope="after one global author comment; brand new parents and locks. No replacement of scored images.",
        ),
    )
    seal(d)


if __name__ == "__main__":
    build(sys.argv[1])
