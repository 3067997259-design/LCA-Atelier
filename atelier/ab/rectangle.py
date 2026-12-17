"""Four existing exposures on each side of the actual revision.

Check a simple identity on the raw RGBA arrays and its invalid cross-edition
uses. Count residuals without displaying or saving any reconstructed artwork.
"""

import argparse
from pathlib import Path
import shutil
import time

import numpy as np

from ..common import verify
from .move_trial import image, BOOK, OLD, NEW, HOME
from .session import scoped, check, save, read, seal, utc

KEYS = ("listen", "down", "small_smile", "reading_smile")


def read_set(folder):
    return [image(folder, tag) for tag in KEYS]


def measure(eyes, lips, ref):
    same = {a.shape for a in (*eyes, *lips, *ref)}
    check(len(same) == 1 and all(a.dtype == np.uint8 for a in (*eyes, *lips, *ref)), "Source mismatch")
    e = eyes[1].astype(np.int16) - eyes[0]
    m = lips[2].astype(np.int16) - lips[0]
    active_e = np.any(e != 0, axis=2)
    active_m = np.any(m != 0, axis=2)
    check(bool(active_e.any() and active_m.any()), "Missing visible change")
    delta = (ref[3].astype(np.int16) - ref[0]) - e - m
    residual = np.max(np.abs(delta), axis=2)
    return dict(
        eye=int(active_e.sum()),
        mouth=int(active_m.sum()),
        overlap=int((active_e & active_m).sum()),
        wrong=int((residual != 0).sum()),
        over8=int((residual > 8).sum()),
        peak=int(residual.max()),
    )


def run(tag):
    begin = time.monotonic()
    out = scoped(HOME, tag)
    out.mkdir()
    for src in (OLD, NEW):
        verify(src)
    rows = {}
    for k, label in read(BOOK)["label"].items():
        early, now = read_set(OLD / k), read_set(NEW / k)
        rows[label] = dict(
            key=k,
            early=measure(early, early, early),
            now=measure(now, now, now),
            prior_eye=measure(early, now, now),
            prior_mouth=measure(now, early, now),
        )
    save(
        out / "results.json",
        dict(
            at=utc(),
            elapsed=time.monotonic() - begin,
            keys=KEYS,
            rows=rows,
            note="Untinted source poses only. Signed residual of the observed dual expression minus old and/or new isolated motion, measured at corresponding fixed coordinates. Not a perception model.",
        ),
    )
    shutil.copyfile(Path(__file__), out / "procedure.py")
    seal(out)
    print(
        {
            k: sum(v[k]["wrong"] == 0 for v in rows.values())
            for k in ("early", "now", "prior_eye", "prior_mouth")
        }
    )
    print(rows["AH09"])


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("name")
    run(p.parse_args().name)
