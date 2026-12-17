"""Restarted-process proof. This reader operates on archived projects only.

Expression rendering reads stack.xml and individual layers. The reference
PNGs are opened afterwards for comparison. The new combinations below have
no reference render, so they are checked on their disjoint support instead.
"""

import runpy
import statistics
import sys
import time
from pathlib import Path

import numpy as np
from PIL import Image

from ..common import verify
from ..canvas import read_ora, render
from .session import WORK, save, seal, read, utc, check, digest, scoped
from .plates import changes, pixel_sha
from .focus import HOME, matrix
from .gaze_move import archive_source


def verify_shape(d, record):
    size, layers = read_ora(d / "proportion.ora")
    check([a.name for a in layers] == ["eyes", "under shifted eyes", "unadjusted"], "Unexpected stack")
    shapes = {}
    for n, name, wanted in [
        (2, "original", record["source"]),
        (1, "ground", record["reconstruction"]["ground"]),
        (0, "reapply", record["parent"]),
    ]:
        test = render(size, layers[n:])
        check(pixel_sha(test) == wanted, "Shape restore failed")
        shapes[name] = wanted
    return shapes


def proof(tag):
    t = time.monotonic()
    root = scoped(HOME, tag)
    verify(root)
    projects = read(root / "project.json")
    verify(HOME / "second-take")
    folder = scoped(HOME, tag + "-proof")
    folder.mkdir()
    script = root / "replay.py"
    current = Path(__file__).with_name("portrait_player.py")
    archived = WORK / "source-as-run/atelier/ab/portrait_player.py"
    if digest(script) != digest(current):
        verify(WORK / "source-as-run")
        check(digest(script) == digest(archived), "Reader drift")
    api = runpy.run_path(str(script))
    action = api["STATES"]
    check(all(list(v) == projects["actions"][k] for k, v in action.items()), "Changed states")
    selection = api["check_selection"]
    replay = api["replay"]
    unroll = api["unroll"]
    reconstruct = api["reconstruct"]
    order = [*action, "down", "relief", "down", "listen"]
    times = []
    rows = {}
    crop = {}
    keys = list(projects["rows"])
    for i, k in enumerate(keys):
        d = root / k
        rec = read(d / "cast.json")
        verify(d)
        shape = verify_shape(d, rec)
        hair = np.asarray(Image.open(d / "scope-hair.png")) > 0
        jaw = np.asarray(Image.open(d / "scope-chin.png")) > 0
        pin = np.asarray(Image.open(d / "scope-pin.png")) > 0
        lip = np.asarray(Image.open(d / "scope-lip.png")) > 0
        eye = np.asarray(Image.open(d / "scope-eye.png")) > 0
        check(not (eye & lip).any(), "Overlapping eye and mouth")
        history = []
        group = unroll(d / "acting.ora", rec["archive"], rec["parent"])
        parent = group[0]
        for state in order:
            start = time.monotonic()
            reread = replay(d, state)
            dt = time.monotonic() - start
            times.append(dt)
            base = Image.open(d / (state + ".png"))
            diff = changes(base, reread)
            changed = changes(parent, reread)
            guard = np.logical_or.reduce([hair, jaw, pin])
            check(not diff.any(), "Reopened output pixels changed")
            check(not (changed & guard).any(), "Protected area changed")
            if state in ("blink", "first", "down", "last"):
                check(not (changed & lip).any(), "Substitution moved mouth")
            if state in ("small_smile", "reply"):
                check(not (changed & eye).any(), "Substitution moved eyes")
            history.append(
                dict(
                    state=state,
                    seconds=dt,
                    n=int(changed.sum()),
                    diff=int(diff.sum()),
                    locked=int((changed & guard).sum()),
                    render=pixel_sha(reread),
                )
            )
        check(history[0]["render"] == history[-1]["render"] == rec["parent"], "Parent undo mismatch")
        check(history[2]["render"] == history[-2]["render"] == history[-4]["render"], "Gaze undo mismatch")
        # Two *combinations* never exported during construction. Only
        # library layers enter these new exposures. No new drawing or sample.
        mixes = {}
        for name, gaze, m in [("read_aloud", "last", "lip speak"), ("pause", "blink", "lip smile")]:
            ids = (*action[gaze], m)
            check(ids not in action.values(), "Duplicate recorded state")
            assembled = reconstruct(group, ids)
            eyes = reconstruct(group, action[gaze])
            speech = reconstruct(group, (m,))
            check(not (changes(eyes, assembled) & ~lip).any(), "Mouth touched gaze")
            check(not (changes(speech, assembled) & ~eye).any(), "Gaze touched mouth")
            check(changes(eyes, assembled).any() and changes(speech, assembled).any(), "No-op combination")
            mix = folder / (k + "-" + name + ".png")
            assembled.save(mix)
            mixes[name] = dict(layers=ids, digest=pixel_sha(assembled), outside=0)
            # Crops are visual aids, never inputs to assembly.
            frame = Image.fromarray((eye | lip).astype(np.uint8)).getbbox()
            x0, y0, x1, y1 = frame
            dx = int(0.23 * (x1 - x0))
            pic = assembled.crop((x0 - dx, y0 - dx, x1 + dx, y1 + dx))
            pic.thumbnail((302, 256))
            canvas = Image.new("RGB", (302, 256), "#fdfbf7")
            canvas.paste(pic, ((302 - pic.width) // 2, (256 - pic.height) // 2))
            crop[k + " " + name] = canvas
        wrong = projects["rows"][keys[(i + 1) % len(keys)]]["corrected"]
        old = read(HOME / "second-take" / k / "cast.json")["parent"]
        bad = {}
        for name, fn in [
            ("wrong_character_base", lambda: unroll(d / "acting.ora", rec["archive"], wrong)),
            ("before_face_correction", lambda: unroll(d / "acting.ora", rec["archive"], old)),
            ("archive_hash", lambda: unroll(d / "acting.ora", "f" * 64, rec["parent"])),
            ("two_gazes", lambda: selection(["under lids", "page left", "page centre"])),
            ("two_mouths", lambda: selection(["lip sigh", "lip speak"])),
            ("open_and_closed", lambda: selection(["under lids", "happy lids", "page centre"])),
            ("duplicate", lambda: selection(["lip smile", "lip smile"])),
            ("detached_lid", lambda: selection(["quiet lids"])),
            ("blank_socket", lambda: selection(["under lids"])),
            ("stray_brow", lambda: selection(["release brow"])),
        ]:
            try:
                fn()
            except ValueError as why:
                bad[name] = str(why)
            else:
                raise ValueError("Conflict not refused: " + name)
        rows[k] = dict(history=history, blocked=bad, extra=mixes, stage=shape)
        print(k, len(history), len(bad), len(mixes), flush=True)
    matrix(crop, 4).save(folder / "combinations.png")
    archive_source(folder, __file__)
    save(
        folder / "proof.json",
        dict(
            at=utc(),
            elapsed_s=time.monotonic() - t,
            order=order,
            loaded=len(times),
            median_s=statistics.median(times),
            results=rows,
            ok=True,
            blocked=sum(len(r["blocked"]) for r in rows.values()),
            combinations=2 * len(keys),
            project=digest(root / "SHA256.json"),
            reader=digest(script),
            sampling=0,
        ),
    )
    seal(folder)


if __name__ == "__main__":
    proof(sys.argv[1])
