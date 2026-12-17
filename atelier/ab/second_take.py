"""Unscored, bounded expression project from all previously judged heads.

No new diffusion steps. No evaluated artwork is passed to an image generator.
The one scored parent also obeys its original edit/clip masks. The other eight
are diagnostic candidates only. They do not acquire accepted status here.
"""

import sys
import shutil
import time
from pathlib import Path

import numpy as np
from PIL import Image

from ..common import verify
from .session import WORK, check, save, read, utc, digest, seal, scoped
from .focus import HOME, matrix, panel
from .plates import pixel_sha, changes, rgb, quant, diff_plate, save_ora, grow
from .gaze_move import archive_source, prepare, project
from .gaze_fit import initial
from .fastening import clusters
from .tender import expressive
from .reading import scan
from .take_reader import unroll, reconstruct, STATES, replay, signature


def cap_plate(layer, permitted):
    a = np.array(layer)
    a[~permitted] = 0
    return Image.fromarray(a)


def selected(k):
    return k == read(WORK / "transfer/parent/receipt.json")["name"]


def compartments(k, im, s):
    h, w = im.height, im.width
    y, x = np.mgrid[:h, :w].astype(np.float32)
    d = s["distance"]
    midx, midy = s["mid"]
    u, v = abs((x - midx) / d), (y - midy) / d
    eyes = (u > 0.083) & (u < 0.852) & (v > -0.165) & (v < 0.497)
    observe = (u > 0.072) & (u < 0.836) & (v > -0.573) & (v < 0.592)
    lip = (u < 0.298) & (v > 0.491) & (v < 0.984)
    relief = observe | lip
    pic = rgb(im)
    risks = clusters(pic, s, 1) + clusters(pic, s, -1)
    check(len(risks) > 0, "Unknown pin in supplementary package")
    pin = grow(np.logical_or.reduce([area for _, area in risks]), int(round(0.047 * d)))
    mother = selected(k)
    if mother:
        verify(WORK / "transfer/parent")
        check(pixel_sha(im) == pixel_sha(Image.open(WORK / "transfer/parent/parent.png")), "New parent")
        for task, region in [("eyes", eyes), ("relief", relief)]:
            home = WORK / "transfer/prepared" / (task + "-layers-3141")
            verify(home)
            cap = np.asarray(Image.open(home / "scope.png")) > 0
            guard = np.asarray(Image.open(home / "pin.png")) > 0
            pin |= guard
            # Adhere to the same written limits as the two official transfer tasks.
            region[:] = cap
        lip = np.asarray(Image.open(WORK / "transfer/prepared/relief-layers-3141/mouth.png")) > 0
    return eyes & ~pin & ~lip, relief & ~pin, pin, lip


def composite(base, stamp):
    out = base.copy()
    for _, material in stamp:
        out = Image.alpha_composite(out, material)
    return out


def support(im):
    return np.array(im.getchannel("A")) > 0


def recipe(im, s, fit, eyes, relief, pin, mouth, folder):
    t = time.monotonic()
    groups = {}
    data = {}
    for name, amount, offset in [
        ("page left", 1.09, -0.039),
        ("page centre", 1.0, 0.0),
        ("page right", 1.09, 0.039),
    ]:
        out, upper, trace = project(im, s, fit, scan(offset), amount)
        groups[name] = [(name, upper)]
        data[name] = dict(tilt=amount, offset=offset, trace=trace, original=pixel_sha(out))
    _, _, stamps, act = expressive(im, s, fit, 0.85)
    data["relief"] = dict(gesture=0.85, solve=act)
    groups["relief"] = stamps
    archive = [("parent", im)]
    for key, items in groups.items():
        cap = relief if key == "relief" else eyes
        plain = composite(im, items)
        protected = [(name, cap_plate(stamp, cap)) for name, stamp in items]
        clipped = composite(im, protected)
        raw_changes = changes(im, plain)
        painted = changes(im, clipped)
        check(not (painted & ~cap).any(), "Out of bounds")
        check(not (painted & pin).any(), "Pin coverage changed")
        check(painted.any(), "Empty edit")
        if key != "relief":
            check(not (painted & mouth).any(), "Gaze moved mouth")
        record = dict(
            before=pixel_sha(plain),
            clipped=pixel_sha(clipped),
            before_n=int(raw_changes.sum()),
            after_n=int(painted.sum()),
            unprotected=int((raw_changes & ~cap).sum()),
            protected=int((painted & ~cap).sum()),
            pin_support=int(pin.sum()),
            pin_modified=int((painted & pin).sum()),
        )
        # Keep the original uncapped, cropped layers as evidence of every
        # auto-correction. They are not used by the offline player.
        files = []
        for src, patch in items:
            rect = patch.getbbox()
            if rect is None:
                continue
            label = "pre-" + src.replace(" ", "-") + ".png"
            patch.crop(rect).save(folder / label)
            files.append(dict(name=src, path=label, bounds=rect))
        record["before_layers"] = files
        data[key]["fence"] = record
        archive.extend([(name, patch, key == "relief") for name, patch in protected])
    return archive, data, time.monotonic() - t


def turn(k, im, s, fit, root):
    start = time.monotonic()
    d = scoped(root, k)
    d.mkdir()
    eyes, relief, pin, mouth = compartments(k, im, s)
    stack, report, cpu = recipe(im, s, fit, eyes, relief, pin, mouth, d)
    Image.fromarray(quant(eyes * 255)).save(d / "eyes-scope.png")
    Image.fromarray(quant(relief * 255)).save(d / "relief-scope.png")
    Image.fromarray(quant(pin * 255)).save(d / "pin.png")
    default = save_ora(d, "acting", stack)
    check(pixel_sha(default) == report["relief"]["fence"]["clipped"], "Mismatching projection")
    for name, x in [("eye", eyes), ("lip", mouth)]:
        if name == "lip":
            Image.fromarray(quant(x * 255)).save(d / "mouth.png")
    body = pixel_sha(im)
    archive = digest(d / "acting.ora")
    project_data = unroll(d / "acting.ora", archive, body)
    state = {}
    for name, parts in STATES.items():
        t = time.monotonic()
        shot = reconstruct(project_data, parts)
        duration = time.monotonic() - t
        touched = changes(im, shot)
        allowed = np.zeros_like(eyes)
        if any(item.startswith("page ") for item in parts):
            allowed |= eyes
        if any(item in {"lids", "cheeks", "eyebrows", "mouth"} for item in parts):
            allowed |= relief
        check(not (touched & ~allowed).any(), "Exposure outside allowed regions")
        check(not (touched & pin).any(), "Pin changed during play")
        check(bool(parts) == bool(touched.any()), "Unexpected static result")
        state[name] = dict(
            enabled=parts,
            rendered=signature(shot),
            changed=int(touched.sum()),
            outside=int((touched & ~allowed).sum()),
            compose_s=duration,
        )
        shot.save(d / (name + ".png"))
        if name in ("relief", "first", "down"):
            diff_plate(im, shot, 4).save(d / (name + "-diff.png"))
    # Verify that the scripted project can change its mind from individual layers.
    check(state["relief"]["rendered"] == pixel_sha(default), "Default view differs")
    example = read(WORK / "transfer/parent/receipt.json")["name"]
    save(
        d / "cast.json",
        dict(
            at=utc(),
            id=k,
            parent=body,
            archive=archive,
            algorithm=report,
            steps=state,
            seconds=time.monotonic() - start,
            cpu_s=cpu,
            transfer_parent=k == example,
            entry="original transfer masks"
            if k == example
            else "new diagnostic masks on post-screen candidates",
        ),
    )
    seal(d)
    return {name: panel(Image.open(d / (name + ".png")), s, 173) for name in STATES}


def build(tag):
    out = scoped(HOME, tag)
    out.mkdir()
    start = time.monotonic()
    archive_source(
        out,
        __file__,
        "edge_lock.py",
        "gaze_move.py",
        "gaze_fit.py",
        "reading.py",
        "focus.py",
        "breath.py",
        "tender.py",
    )
    shutil.copyfile(Path(__file__).with_name("take_reader.py"), out / "replay.py")
    figures = {}
    rows = {}
    for k, im, s, fit in prepare():
        t = time.monotonic()
        observed = initial(im, s)
        check(fit == observed, "Re-reading changed the eye geometry")
        locate = time.monotonic() - t
        cells = turn(k, im, s, observed, out)
        for name, fragment in cells.items():
            figures[k + "  " + name] = fragment
        prior = read(out / k / "cast.json")
        rows[k] = dict(
            parent=pixel_sha(im),
            cpu_s=prior["cpu_s"],
            solve_eyes_s=locate,
            seconds=prior["seconds"],
            record=digest(out / k / "SHA256.json"),
        )
        print(k, round(prior["seconds"], 2), file=sys.stdout, flush=True)
    ident = list(rows)
    for idx, arm in enumerate(("Q0", "Q1", "Q2")):
        for label, group in [
            ("story", ("listen", "first", "down", "last", "relief")),
            ("mix", ("listen", "small_smile", "reading_smile")),
        ]:
            matrix(
                {k + "  " + s: figures[k + "  " + s] for k in ident if f"-{arm}-" in k for s in group},
                len(group),
            ).save(out / (arm + "-" + label + ".png"))
    save(
        out / "production.json",
        dict(
            at=utc(),
            elapsed_s=time.monotonic() - start,
            rows=rows,
            release="supplement only. Same candidates after visual screening. Zero new inference.",
            samples=0,
            adoption=None,
        ),
    )
    seal(out)


def prove(tag):
    from .take_reader import check_selection
    import statistics

    t = time.monotonic()
    folder = scoped(HOME, tag)
    verify(folder)
    trial = read(folder / "production.json")
    out = scoped(HOME, tag + "-test")
    out.mkdir()
    paths = list(trial["rows"])
    steps = ["listen", "first", "down", "last", "relief", "small_smile", "reading_smile", "down", "listen"]
    elapsed = []
    details = {}
    rejects = {}
    for n, k in enumerate(paths):
        f = folder / k
        cast = read(f / "cast.json")
        history = []
        for action in steps:
            stamp = time.monotonic()
            outpic = replay(f, action)
            seconds = time.monotonic() - stamp
            elapsed.append(seconds)
            comparison = Image.open(f / (action + ".png"))
            diff = changes(comparison, outpic)
            check(not diff.any(), "Saved render mismatch")
            history.append(
                dict(
                    action=action, against_png=int(diff.sum()), seconds=seconds, rendered=signature(outpic)
                )
            )
        check(
            history[2]["rendered"] == history[-2]["rendered"]
            and history[0]["rendered"] == history[-1]["rendered"],
            "Sequence lost identity",
        )
        wrong = trial["rows"][paths[(n + 1) % len(paths)]]["parent"]
        failed = {}
        for label, fn in [
            ("eye_conflict", lambda: check_selection(["page left", "lids"])),
            ("two_pages", lambda: check_selection(["page left", "page right"])),
            ("wrong_source", lambda: unroll(f / "acting.ora", cast["archive"], wrong)),
            ("wrong_file", lambda: unroll(f / "acting.ora", "0" * 64, cast["parent"])),
            ("missing_layer", lambda: check_selection(["fictional"])),
        ]:
            try:
                fn()
            except ValueError as problem:
                failed[label] = str(problem)
            else:
                raise ValueError("Accepted conflict " + label)
        rejects[k] = failed
        details[k] = history
    save(
        out / "playback.json",
        dict(
            at=utc(),
            elapsed_s=time.monotonic() - t,
            order=steps,
            results=details,
            blocked=rejects,
            project=digest(folder / "SHA256.json"),
            states=len(elapsed),
            unique=len(paths) * len(STATES),
            inference=0,
            all_equal=True,
            median_reload_s=statistics.median(elapsed),
        ),
    )
    archive_source(out, __file__, "take_reader.py")
    seal(out)
    print(
        "projects",
        len(details),
        "reconstructions",
        len(elapsed),
        "median",
        round(statistics.median(elapsed), 4),
    )


if __name__ == "__main__":
    if sys.argv[1] == "make":
        build(sys.argv[2])
    elif sys.argv[1] == "proof":
        prove(sys.argv[2])
    else:
        raise ValueError("Need make or proof")
